"""Linux upgrade transaction with real archives, age, SQLite and SIGKILL.

Service/Kubernetes effects are modeled here. The real-cluster hold/Helm/fence case
is separate; systemd, native Kine encoding and physical reboot remain release gates.
Only the disposable container filesystem is used.
"""
import copy
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, '/installer')
import maintenance as m
import monitored
import upgrade_host as host
import upgrade as u
import upgrade_transaction as transaction
import upgrade_payload as payload

BASE = Path('/sandbox')
IDENTITY = {'platformVersion': '0.2.1', 'platformCommit': 'a' * 40,
            'k3sVersion': 'v1.36.5+k3s1', 'architecture': 'amd64',
            'nodeName': 'owned-upgrade-sandbox', 'installationID': '123456abcdef'}


def sql(path, statement):
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db: db.executescript(statement)


class Sandbox(host.UpgradeHost):
    def __init__(self, journal):
        super().__init__(journal)
        self.plan = json.loads((BASE / 'plan.json').read_text())

    def preflight(self, inputs): return copy.deepcopy(self.plan)
    def identity(self): return dict(IDENTITY)

    def stage(self, inputs, journal):
        work = journal.directory / ('upgrade-' + journal.data['id']); work.mkdir(mode=0o700)
        target = work / 'target'; target.mkdir()
        for name in host.BUNDLE_MEMBERS: (target / name).write_bytes(b'target package fixture')
        (work / 'source-bundle.tar.gz').write_bytes(b'protected original OCI bundle fixture')
        (work / 'source').mkdir()
        source = {'version': '0.2.1', 'images': {'platform': 'source-image'}}
        target_info = {'version': '0.2.4', 'commit': 'b' * 40, 'architecture': 'amd64', 'images': {'platform': 'target-image'}}
        if (BASE / 'migrate').exists():
            old = json.loads(Path('/baselines.json').read_text())[0]['upgradeCompatibility']
            source.update(version='0.2.5', commit=u.TOKEN_SOURCE_COMMIT, upgradeProtocol=1, upgradeCompatibility=old)
            target_info.update(version='0.3.0', upgradeProtocol=1,
                               upgradeCompatibility={**old, 'migrations': old['migrations'] + [u.TOKEN_MIGRATION]})
            assert u.token_transition(source, target_info)
        return {'work': str(work), 'source': source, 'target': target_info,
                'sourceBundleSHA256': m.sha256(work / 'source-bundle.tar.gz'),
                'targetFiles': {n: m.sha256(target / n) for n in host.BUNDLE_MEMBERS},
                'output': str(BASE / 'backup.age'), 'recipient': (BASE / 'recipient').read_text()}

    def fence(self, plan, operation): self.write_fence(plan, operation)
    def recheck(self, data): return copy.deepcopy(self.plan)
    def quiesce(self, plan):
        work = self.work(self.journal.data)
        (work / 'workloads.oci.tar').write_bytes(b'protected workload OCI fixture')
        path = work / 'cluster-state.json'
        m.atomic(path, json.dumps(host.cluster_state(self), sort_keys=True).encode())
        self.journal.save(clusterStateSHA256=m.sha256(path))
        (BASE / 'running').write_text('no')
    def stop_all(self, plan): (BASE / 'running').write_text('no')
    def assert_stopped(self): assert (BASE / 'running').read_text() == 'no'
    def start_cluster(self): (BASE / 'running').write_text('yes')
    def import_images(self, directory, metadata): pass
    def import_workloads(self, data): pass
    def scale(self, deployment, replicas): pass

    def apply(self, data):
        self.start_cluster()
        if (BASE / 'migrate').exists():
            sql(Path(data['plan']['database']), (Path('/migrations') / u.TOKEN_MIGRATION['name']).read_text() +
                "INSERT INTO schema_migrations VALUES('0007_machine_tokens.sql', '2026-12-16T10:00:00Z');")
        if (BASE / 'fail-target').exists():
            sql(Path(data['plan']['database']), "UPDATE sessions SET id='target-session';UPDATE history SET value='target-history';")
            app = Path(data['plan']['volumes'][1]['path'])
            sql(app / 'notes.db', "UPDATE notes SET value='target-database';")
            (app / 'upload.bin').write_bytes(b'target-upload')
            (m.STATE / 'pki/ca.key').write_bytes(b'target-ca')
            sql(m.SERVER / 'db/state.db', "UPDATE cluster SET value='target-cluster';")
            (m.TOOLS / 'maintenance.py').write_bytes(b'target helper')
            monitored.change_stores(data['plan'])
            for name in payload.MONITORING_TOOLS:
                if not (m.TOOLS / name).exists():
                    shutil.copyfile('/installer/'+name, m.TOOLS / name)
            raise RuntimeError('injected target failure after real state mutation')
        self.verify_target(data)

    def probe_broker(self, data, target):
        assert json.loads((Path(data['plan']['database']).parent / '.maintenance/request').read_text()) == 'upgrade-' + data['id'][:24]

    def kube(self, *args):
        if args[:2] == ('get', 'namespace'): return None
        if args[:2] == ('get', 'pv'):
            v = next(v for v in self.plan['volumes'] if v['uid'] == args[2])
            return {'metadata': {'uid': v['pvUID']}, 'spec': {'claimRef': {'uid': v['uid']}, 'hostPath': {'path': v['path']}}}
        kind = args[3]; name = args[4]; namespace = args[1]
        if name == '-o':
            if kind == 'secret':
                with sqlite3.connect(m.SERVER / 'db/state.db') as db: value = db.execute('SELECT value FROM cluster').fetchone()[0]
                return {'items': [{'metadata': {'uid': 'source-secret', 'name': 'owned-secret'}, 'type': 'Opaque', 'data': {'value': value}}]}
            return {'items': []}
        if kind == 'deployment':
            d = next(d for d in self.plan['deployments'] if d['name'] == name and d['namespace'] == namespace)
            image = self.journal.data['target' if (BASE / 'target-running').exists() else 'source']['images']['platform']
            return {'metadata': {'uid': d['uid']}, 'spec': {'replicas': 1 if name == 'platform' else 0,
                    'template': {'spec': {'containers': [{'image': image}]}}}}
        if kind == 'pvc':
            v = next(v for v in self.plan['volumes'] if v['namespace'] == namespace and v['name'] == name)
            return {'metadata': {'uid': v['uid']}, 'spec': {'volumeName': v['uid']}}
        raise AssertionError('unexpected Kubernetes fixture request')

    def verify_monitoring(self, plan, scale):
        # The K3s owner-chain and scale checks run against the disposable cluster.
        if 'monitoring' in plan:
            assert scale == (0,)
            monitored.verify_stores(plan)
        else:
            super().verify_monitoring(plan, scale)

    def verify_target(self, data):
        (BASE / 'target-running').touch()
        self.verify_held(data, True)

    def restore(self, data):
        (BASE / 'target-running').unlink(missing_ok=True)
        super().restore(data)

    def resume_held(self, data):
        assert data['phase'] == 'resuming' and data['outcome'] in ('source', 'target')
        self.start_cluster()

    def release(self, data):
        assert data['phase'] == 'unfencing'
        self.start_cluster(); m.unfence(data['plan'])


def setup(migrate=False):
    for path in (m.STATE, m.SERVER, m.STORAGE, m.TOOLS, m.WORK, Path('/etc/rancher/k3s'), BASE):
        if path.exists(): shutil.rmtree(path)
        path.mkdir(mode=0o700, parents=True)
    (BASE / 'running').write_text('yes')
    (m.STATE / 'owner').write_text('piotrek1459/k8s-internal-platform\n')
    (m.STATE / 'release.env').write_text('PLATFORM_VERSION=0.2.1\nPLATFORM_COMMIT=' + IDENTITY['platformCommit'] + '\n')
    (m.STATE / 'maintenance-identity.json').write_text(json.dumps({'installationID': IDENTITY['installationID']}))
    (m.STATE / 'pki').mkdir(); (m.STATE / 'pki/ca.key').write_bytes(b'original private CA fixture')
    Path('/etc/rancher/k3s/config.yaml').write_text('secrets-encryption: true\n')
    (m.SERVER / 'token').write_text('original private token fixture')
    sql(m.SERVER / 'db/state.db', "CREATE TABLE cluster(value);INSERT INTO cluster VALUES('source-cluster');")
    volumes = []
    for ns, name in (('platform-system', 'platform-metadata'), ('platform-apps', 'data')):
        uid = str(uuid.uuid4()); path = m.STORAGE / ('pvc-' + uid + '_' + ns + '_' + name); path.mkdir()
        volumes.append({'namespace': ns, 'name': name, 'uid': uid, 'path': str(path), 'pvUID': str(uuid.uuid4())})
    db = Path(volumes[0]['path']) / 'platform.db'
    migrations = sorted(Path('/migrations').glob('*.sql'))[:-1]
    sql(db, "CREATE TABLE schema_migrations(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL);")
    for path in migrations:
        sql(db, path.read_text() + f"INSERT INTO schema_migrations VALUES('{path.name}','original');")
    sql(db, "INSERT INTO administrators VALUES('original-admin','hash','now','now');"
        "INSERT INTO sessions VALUES('original-session','original-admin','now','later',NULL);"
        "CREATE TABLE history(value);INSERT INTO history VALUES('original-history');"
        "INSERT INTO secrets(id,owner,name,created_at) VALUES('secret','admin','original-secret','now');"
        "INSERT INTO registry_credentials(id,registry,label,k8s_secret_name,created_at) "
        "VALUES('credential','registry','test','original-credential','now');")
    if migrate:
        (BASE / 'migrate').touch()
        IDENTITY.update(platformVersion='0.2.5', platformCommit=u.TOKEN_SOURCE_COMMIT)
        (m.STATE / 'release.env').write_text('PLATFORM_VERSION=0.2.5\nPLATFORM_COMMIT=' + u.TOKEN_SOURCE_COMMIT + '\n')
    app = Path(volumes[1]['path']); (app / 'upload.bin').write_bytes(bytes(range(256)) * 100)
    sql(app / 'notes.db', "CREATE TABLE notes(value);INSERT INTO notes VALUES('source-database');")
    for name in payload.TOOL_NAMES: (m.TOOLS / name).write_text('# original source helper ' + name + '\n')
    plan = {'identity': IDENTITY, 'deployments': [{'namespace': 'platform-system', 'name': 'platform', 'uid': str(uuid.uuid4()), 'replicas': 1}],
            'volumes': volumes, 'database': str(db), 'schemas': [p.name for p in migrations], 'charts': [],
            'capturedAt': None, 'home': None, 'agent': None}
    if migrate:
        # Legacy source without the optional module, including failed apply.
        for name in payload.MONITORING_TOOLS: (m.TOOLS / name).unlink()
    else:
        monitored.add_profile(plan)
    (BASE / 'plan.json').write_text(json.dumps(plan))
    result = subprocess.run(['age-keygen', '-o', str(BASE / 'identity')], capture_output=True, check=True)
    recipient = subprocess.check_output(['age-keygen', '-y', str(BASE / 'identity')], text=True).strip()
    (BASE / 'recipient').write_text(recipient)
    return plan


def child(command, phase=''):
    journal = m.Journal(m.WORK); adapter = Sandbox(journal)
    def checkpoint(observed):
        if observed == phase: os.kill(os.getpid(), signal.SIGKILL)
    engine = transaction.Transaction(adapter, journal, checkpoint)
    try:
        if command == 'prepare': engine.prepare(None)
        elif command == 'apply': engine.apply(BASE / 'receipt.json')
        else: engine.resume()
    finally: journal.close()


def copied_receipt():
    data = json.loads((m.WORK / 'journal.json').read_text())
    copied = BASE / 'independent-copy.age'; shutil.copyfile(BASE / 'backup.age', copied)
    # Invoke the actual verifier as another process, with a copied archive and
    # private key outside the platform STATE/tools/staging tree.
    command = [sys.executable, '/installer/upgrade_payload.py', '--archive', str(copied),
               '--identity', str(BASE / 'identity'), '--expected-sha256', data['receipt']['archiveSHA256'],
               '--receipt', str(BASE / 'receipt.json')]
    wrong_sha = list(command); wrong_sha[wrong_sha.index('--expected-sha256') + 1] = '0' * 64
    assert subprocess.run(wrong_sha, capture_output=True).returncode != 0
    assert not (BASE / 'receipt.json').exists()
    subprocess.run(['age-keygen', '-o', str(BASE / 'wrong-identity')], capture_output=True, check=True)
    wrong_key = list(command); wrong_key[wrong_key.index('--identity') + 1] = str(BASE / 'wrong-identity')
    assert subprocess.run(wrong_key, capture_output=True).returncode != 0
    assert not (BASE / 'receipt.json').exists()
    subprocess.run(command, capture_output=True, check=True)
    assert json.loads((BASE / 'receipt.json').read_text()) == data['receipt']
    original = (BASE / 'receipt.json').read_bytes()
    assert subprocess.run(command, capture_output=True).returncode != 0
    assert (BASE / 'receipt.json').read_bytes() == original


def main():
    if len(sys.argv) > 1:
        child(*sys.argv[1:]); return
    observations = []
    for failure in (False, True):
        plan = setup(); before = host.business_state(plan)
        child('prepare'); copied_receipt()
        if failure: (BASE / 'fail-target').touch()
        try: child('apply')
        except m.MaintenanceError: assert failure
        data = json.loads((m.WORK / 'journal.json').read_text())
        assert data['phase'] == 'complete' and data['outcome'] == ('source' if failure else 'target')
        assert host.business_state(plan) == before
        monitored.verify_stores(plan)
        assert (m.TOOLS / 'maintenance.py').read_text().startswith('# original source helper')
        observations.append('target-failure-full-state-restore' if failure else 'successful-commit-preservation')
    for phase in ('quiescing', 'snapshotting', 'applying', 'verifying', 'recovering', 'recovery-verifying', 'committed', 'resuming', 'unfencing'):
        plan = setup(); before = host.business_state(plan)
        command = 'prepare' if phase in ('quiescing', 'snapshotting') else 'apply'
        if command == 'apply': child('prepare'); copied_receipt()
        if phase in ('recovering', 'recovery-verifying'): (BASE / 'fail-target').touch()
        result = subprocess.run([sys.executable, __file__, command, phase], capture_output=True)
        assert result.returncode == -signal.SIGKILL, (phase, result.returncode, result.stderr[-300:])
        child('resume')
        data = json.loads((m.WORK / 'journal.json').read_text())
        assert data['phase'] == 'complete' and host.business_state(plan) == before
        observations.append('SIGKILL-resume-' + phase)
    for failure in (False, True):
        plan = setup(migrate=True)
        before = host.business_state(plan)
        child('prepare')
        copied_receipt()
        if failure:
            (BASE / 'fail-target').touch()
        try:
            child('apply')
        except m.MaintenanceError:
            assert failure
        data = json.loads((m.WORK / 'journal.json').read_text())
        assert data['phase'] == 'complete' and data['outcome'] == ('source' if failure else 'target')
        assert host.business_state(plan, migrated_tokens=not failure) == before
        if failure: assert all(not (m.TOOLS/name).exists() for name in payload.MONITORING_TOOLS)
        with sqlite3.connect(plan['database']) as db:
            assert bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='machine_tokens'").fetchone()) != failure
        observations.append('migrated-target-failure-full-restore' if failure else 'migrated-target-commit')
    print(json.dumps({'passed': True, 'checks': observations, 'cases': len(observations),
                      'tokenMigrationAndRecovery': True, 'monitoringFilesPreserved': True, 'legacyHelperRecovery': True,
                      'actualAgeAndCopiedArchiveVerifier': True, 'actualColdSQLiteAndFileRestore': True,
                      'actualSIGKILL': True, 'modeledSystemdAndKubernetes': True, 'physicalReboot': False}))


if __name__ == '__main__':
    os.umask(0o077)
    main()
