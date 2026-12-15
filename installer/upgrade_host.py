"""Owned Linux host effects for the upgrade transaction.

The coordinator owns phase decisions. This adapter performs bounded effects and
never treats Helm rollback as recovery or removes a mutation fence before commit.
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import tarfile
import tempfile
import time

import maintenance as m
import upgrade as u
import upgrade_payload as payload

IMAGE_FILES = {'platform': 'platform-image.oci.tar', 'v1': 'demo-v1.oci.tar',
               'v2': 'demo-v2.oci.tar', 'v3': 'demo-v3.oci.tar',
               'persistence-v1': 'persistence-v1.oci.tar', 'persistence-v2': 'persistence-v2.oci.tar'}
BUNDLE_MEMBERS = {'release.env', 'release.json', 'namespace.yaml', 'platform-chart.tgz'} | set(IMAGE_FILES.values())
REVIEWED_LEGACY = '63f0652a1841fad13f39c22a6491d6536362892d'


def copy_private(source, destination):
    info = source.lstat()
    m.require(stat.S_ISREG(info.st_mode) and not source.is_symlink(), 'input is not a regular file')
    with source.open('rb') as stream, destination.open('xb') as output:
        shutil.copyfileobj(stream, output, 1024 * 1024)
        output.flush(); os.fsync(output.fileno())
    m.syncdir(destination.parent)


def unpack_bundle(source, checksum, directory, source_identity):
    name = 'platform-v' + source_identity['version'] + '-linux-' + source_identity['architecture'] + '.tar.gz'
    m.require(source.name == name and source.is_file() and not source.is_symlink()
              and source.stat().st_size <= 1024**3, 'source bundle identity or size differs')
    records = [line.split() for line in checksum.read_text().splitlines() if line.strip()]
    matches = [r for r in records if len(r) == 2 and r[1] == name]
    m.require(len(matches) == 1 and re.fullmatch(r'[0-9a-f]{64}', matches[0][0])
              and m.sha256(source) == matches[0][0], 'source bundle checksum differs')
    directory.mkdir(mode=0o700)
    with tarfile.open(source, 'r:gz') as archive:
        entries = []
        for entry in archive:
            entries.append(entry)
            m.require(len(entries) <= len(BUNDLE_MEMBERS), 'unexpected source bundle members')
        m.require(len(entries) == 10 and {e.name for e in entries} == BUNDLE_MEMBERS
                  and all(e.isfile() and not e.issparse() for e in entries)
                  and sum(e.size for e in entries) <= 8 * 1024**3, 'invalid source bundle members')
        for entry in entries:
            with archive.extractfile(entry) as stream, (directory / entry.name).open('xb') as output:
                shutil.copyfileobj(stream, output, 1024 * 1024)
    metadata = json.loads((directory / 'release.json').read_text())
    m.require(all(metadata.get(k) == source_identity[k] for k in u.ENVIRONMENT), 'source bundle is not the installed release')
    return metadata


def verify_images(directory, metadata):
    m.require(set(metadata['images']) == set(IMAGE_FILES), 'incomplete recovery image set')
    for key, name in IMAGE_FILES.items():
        reference = metadata['images'][key]
        m.require(isinstance(reference, str) and re.fullmatch(r'platform\.local/[a-z-]+@sha256:[0-9a-f]{64}', reference), 'invalid native image reference')
        with tarfile.open(directory / name) as archive:
            entries = []
            for entry in archive:
                entries.append(entry)
                m.require(len(entries) <= 10000, 'too many OCI members')
            m.require(len(entries) == len({e.name for e in entries}) and all(e.isfile() for e in entries), 'invalid OCI members')
            for entry in entries:
                m.require(entry.name in ('oci-layout', 'index.json') or re.fullmatch(r'blobs/sha256/[0-9a-f]{64}', entry.name), 'unexpected OCI member')
                if entry.name.startswith('blobs/'):
                    value = hashlib.sha256()
                    with archive.extractfile(entry) as stream:
                        for block in iter(lambda: stream.read(1024 * 1024), b''): value.update(block)
                    m.require(value.hexdigest() == entry.name.rsplit('/', 1)[1], 'OCI blob checksum differs')
            def document(name):
                member = archive.getmember(name)
                m.require(member.size <= 2 * 1024**2, 'oversized OCI metadata')
                return json.load(archive.extractfile(member))
            index = document('index.json')
            m.require(len(index['manifests']) == 1 and index['manifests'][0]['digest'] == reference.split('@')[1]
                      and index['manifests'][0]['platform'] == {'os': 'linux', 'architecture': metadata['architecture']}, 'OCI root/architecture differs')
            manifest = document('blobs/sha256/' + reference.split(':')[-1])
            config = document('blobs/sha256/' + manifest['config']['digest'].split(':')[1])
            m.require(config['os'] == 'linux' and config['architecture'] == metadata['architecture']
                      and config['config']['Labels']['org.opencontainers.image.version'] == (metadata['version'] if key == 'platform' else key), 'OCI version differs')


def business_state(plan):
    result = {}
    with contextlib.closing(sqlite3.connect(Path(plan['database']).as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        m.require(db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', 'platform database integrity failure')
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        for table in tables:
            if table == 'observed_status': continue
            m.require(re.fullmatch(r'[a-z_]+', table), 'unsupported database table')
            rows = db.execute('SELECT * FROM "' + table + '"').fetchall()
            schema = db.execute('SELECT sql FROM sqlite_master WHERE name=?', (table,)).fetchone()[0]
            canonical = sorted(repr(row) for row in rows)
            result[table] = hashlib.sha256((schema + repr(canonical)).encode()).hexdigest()
    files = {}
    for volume in plan['volumes']:
        if not volume['path']: continue
        root = Path(volume['path'])
        for logical, real in m.walk(root, root.resolve()):
            if not real.is_file(): continue
            if volume['namespace'] == 'platform-system' and logical.name in ('platform.db', 'platform.db-wal', 'platform.db-shm'):
                continue
            files[str(logical)] = m.sha256(real)
    config = {str(logical): m.sha256(real) for logical, real in m.walk(m.STATE, m.STATE.resolve())
              if real.is_file() and logical.name not in ('release.env', 'release.json')}
    return {'tables': result, 'files': files, 'config': config}


class UpgradeHost(m.Host):
    def __init__(self, journal): self.journal = journal

    def helm(self, *args):
        return m.run([m.TOOLS / 'helm', '--kubeconfig=/etc/rancher/k3s/k3s.yaml', *args], timeout=300)

    def import_images(self, directory, metadata):
        verify_images(directory, metadata)
        for key, name in IMAGE_FILES.items():
            m.run([m.TOOLS / 'ctr', '--namespace', 'k8s.io', 'images', 'import', '--local', '--digests',
                   '--base-name', metadata['images'][key].split('@')[0], directory / name])

    def preflight(self, inputs):
        u.validate_state_directory(m.STATE)
        installed = u.environment(m.STATE / 'release.env')
        baselines = json.loads((Path(__file__).parent / 'baselines.json').read_text())
        source, _ = u.source_metadata(m.STATE, baselines, installed)
        m.require(source.get('upgradeProtocol') == 1 or source['commit'] == REVIEWED_LEGACY,
                  'source release has no reviewed executable upgrade path')
        report = u.inspect_host(inputs.bundle, json.loads((inputs.bundle / 'release.json').read_text())['version'],
                                source['architecture'], baselines, self, m.STATE, self.journal.directory)
        m.require(report['assessment'] == 'compatible-inputs', 'upgrade compatibility assessment is blocked')
        target = json.loads((inputs.bundle / 'release.json').read_text())
        m.require(type(target.get('upgradeProtocol')) is int and target['upgradeProtocol'] == 1,
                  'target does not implement the upgrade protocol')
        m.require(re.fullmatch(r'age1[0-9a-z]{58}', inputs.recipient), 'a native age X25519 public recipient is required')
        output = inputs.output.absolute()
        m.require(output.parent.is_dir() and not output.parent.is_symlink() and not output.parent.stat().st_mode & 0o077
                  and not output.exists() and not output.is_symlink(), 'encrypted recovery destination must be new and private')
        plan = self.inventory()
        with contextlib.closing(sqlite3.connect(Path(plan['database']).as_uri() + '?mode=ro', uri=True)) as db:
            m.require(db.execute('SELECT count(*) FROM administrators').fetchone()[0] == 1, 'upgrade requires a configured administrator')
        for deployment in self.kube('get', 'deployments', '-A', '-o', 'json')['items']:
            m.require(deployment.get('status', {}).get('availableReplicas', 0) >= deployment['spec'].get('replicas', 1), 'resolve unhealthy workloads before upgrade')
        with tempfile.TemporaryDirectory(prefix='upgrade-preflight-', dir=self.journal.directory) as name:
            directory = Path(name) / 'source'
            actual = unpack_bundle(inputs.source_bundle, inputs.source_checksum, directory, source)
            m.require(actual['images']['platform'] == installed['PLATFORM_IMAGE'], 'source recovery image differs')
            if 'upgradeCompatibility' in actual:
                m.require(actual['upgradeCompatibility'] == source['upgradeCompatibility'], 'source recovery contract differs')
            verify_images(directory, actual)
        verify_images(inputs.bundle, target)
        paths = [m.SERVER, m.STATE] + [Path(v['path']) for v in plan['volumes'] if v['path']]
        total = m.check_space(paths, [self.journal.directory, output.parent])
        images = inputs.source_bundle.stat().st_size + sum((inputs.bundle / name).stat().st_size for name in BUNDLE_MEMBERS)
        images += sum(image.get('sizeBytes', 0) for node in self.kube('get', 'nodes', '-o', 'json')['items']
                      for image in node.get('status', {}).get('images', []))
        for directory in (self.journal.directory, output.parent):
            m.require(shutil.disk_usage(directory).free > 4 * total + 8 * images + 256 * 1024**2,
                      'insufficient upgrade snapshot/image staging space')
        m.run(['/usr/bin/age', '--encrypt', '--recipient', inputs.recipient], input=b'preflight')
        return plan

    def stage(self, inputs, journal):
        work = journal.directory / ('upgrade-' + journal.data['id'])
        m.private_directory(work)
        target = work / 'target'; target.mkdir(mode=0o700)
        for name in BUNDLE_MEMBERS: copy_private(inputs.bundle / name, target / name)
        copy_private(inputs.source_bundle, work / 'source-bundle.tar.gz')
        source_identity = u.source_metadata(m.STATE, json.loads((Path(__file__).parent / 'baselines.json').read_text()),
                                            u.environment(m.STATE / 'release.env'))[0]
        source_dir = work / 'source'
        source = unpack_bundle(inputs.source_bundle, inputs.source_checksum, source_dir, source_identity)
        m.require(all(source['images'].get(key) == value for key, value in source_identity['images'].items()),
                  'staged source images differ from the installed identity')
        source.setdefault('upgradeCompatibility', source_identity['upgradeCompatibility'])
        m.require(source['upgradeCompatibility'] == source_identity['upgradeCompatibility'], 'staged source compatibility differs')
        verify_images(source_dir, source)
        target_metadata = json.loads((target / 'release.json').read_text())
        self.import_images(target, target_metadata)
        # Execute only a read-only diagnostic process, with no host mounts or
        # Kubernetes credentials. All temporary container/task resources are removed.
        name = 'platform-upgrade-contract-' + journal.data['id']
        contract = json.loads(m.run([m.TOOLS / 'ctr', '--namespace', 'k8s.io', 'run', '--rm', '--read-only',
                                    '--user', '65532:65532', target_metadata['images']['platform'], name,
                                    '/platform', '--upgrade-contract']))
        m.require(contract.get('formatVersion') == 1 and contract.get('version') == target_metadata['version']
                  and all(row == [contract['chartVersion'], contract['chartArtifactDigest']]
                          for row in journal.data['plan']['charts']), 'target cannot execute a frozen chart artifact')
        values = json.loads(self.helm('get', 'values', 'platform', '-n', 'platform-system', '-o', 'json')) or {}
        m.require(values.get('upgradeHold', False) is False, 'source chart is already held')
        m.atomic(work / 'source-values.json', json.dumps(values).encode())
        return {'work': str(work), 'source': source, 'target': target_metadata,
                'sourceBundleSHA256': m.sha256(work / 'source-bundle.tar.gz'),
                'targetFiles': {name: m.sha256(target / name) for name in BUNDLE_MEMBERS},
                'output': str(inputs.output.absolute()), 'recipient': inputs.recipient}

    def work(self, data):
        path = Path(data['work'])
        m.require(path.parent == self.journal.directory and path.name == 'upgrade-' + data['id'] and not path.is_symlink(), 'unsafe recovery staging directory')
        m.private_directory(path)
        return path

    def fence(self, plan, operation): m.fence(plan, 'upgrade-' + operation[:24])

    def recheck(self, data):
        plan = self.inventory()
        m.require(plan['identity'] == data['plan']['identity'] and plan['database'] == data['plan']['database'], 'installation changed while fencing')
        report = u.assessment(data['source'], data['target'], plan)
        m.require(report['assessment'] == 'compatible-inputs' and plan['charts'] == data['plan']['charts'], 'execution contract changed while fencing')
        return plan

    def quiesce(self, plan):
        # Preserve running application, gateway and system images independently
        # of containerd/kubelet cache GC. This archive is part of both local and
        # encrypted off-device recovery material, including private app images.
        available = set(m.run([m.TOOLS / 'ctr', '-n', 'k8s.io', 'images', 'ls', '-q']).decode().splitlines())
        images = set()
        for deployment in self.kube('get', 'deployments', '-A', '-o', 'json')['items']:
            spec = deployment['spec']['template']['spec']
            for container in spec.get('containers', []) + spec.get('initContainers', []):
                reference = container['image']
                candidates = [reference, 'docker.io/' + reference, 'docker.io/library/' + reference]
                chosen = next((name for name in candidates if name in available), None)
                m.require(chosen is not None, 'a workload image is unavailable for protected recovery')
                images.add(chosen)
        m.require(images, 'no recoverable workload images found')
        archive = self.work(self.journal.data) / 'workloads.oci.tar'
        m.run([m.TOOLS / 'ctr', '-n', 'k8s.io', 'images', 'export', '--platform',
               'linux/' + self.journal.data['source']['architecture'], archive, *sorted(images)], timeout=3600)
        with archive.open('rb') as stream: os.fsync(stream.fileno())
        super().quiesce(plan)

    def snapshot(self, data):
        work = self.work(data); plan = data['plan']; plan['capturedAt'] = time.time()
        self.assert_stopped()
        state = business_state(plan)
        m.atomic(work / 'state.json', json.dumps(state, sort_keys=True).encode())
        snapshot = m.pack(work, plan)
        m.inspect_payload(snapshot, plan['identity'], snapshot.stat().st_size)
        with tarfile.open(work / 'tools.tar', 'w') as archive:
            for name in sorted(payload.TOOL_NAMES):
                path = m.TOOLS / name
                if not path.exists(): continue
                m.require(path.is_file() and not path.is_symlink(), 'unsafe source helper')
                info = archive.gettarinfo(str(path), arcname=name)
                with path.open('rb') as stream: archive.addfile(info, stream)
        manifest = payload.create(work / 'recovery.tar', {
            'payload.tar': snapshot, 'tools.tar': work / 'tools.tar',
            'source-bundle.tar.gz': work / 'source-bundle.tar.gz', 'workloads.oci.tar': work / 'workloads.oci.tar'},
            {'transactionID': data['id'], 'source': plan['identity'],
             'target': {k: data['target'][k] for k in ('version', 'commit', 'architecture')}, 'proof': secrets.token_hex(32)})
        with tempfile.TemporaryDirectory(prefix='verify-', dir=work) as directory:
            verified, manifest_hash = payload.verify(work / 'recovery.tar', Path(directory))
        m.require(verified == manifest, 'recovery envelope verification differs')
        m.run(['/usr/bin/age', '--encrypt', '--recipient', data['recipient'], '--output', work / 'backup.age', work / 'recovery.tar'], timeout=3600)
        encrypted = work / 'backup.age'
        with encrypted.open('rb') as stream: os.fsync(stream.fileno())
        destination = Path(data['output'])
        fd, temporary = tempfile.mkstemp(prefix='.upgrade-', dir=destination.parent)
        try:
            with os.fdopen(fd, 'wb') as output, encrypted.open('rb') as source:
                shutil.copyfileobj(source, output, 1024 * 1024); output.flush(); os.fsync(output.fileno())
            os.link(temporary, destination); m.syncdir(destination.parent)
        finally: Path(temporary).unlink(missing_ok=True)
        checksum = m.sha256(destination)
        m.require(checksum == m.sha256(encrypted), 'published recovery archive differs')
        os.chown(destination, int(os.environ.get('SUDO_UID', '0')), int(os.environ.get('SUDO_GID', '0')))
        return {'recoverySHA256': m.sha256(work / 'recovery.tar'), 'stateSHA256': m.sha256(work / 'state.json'),
                'receipt': payload.receipt(manifest, manifest_hash, checksum), 'archiveBytes': destination.stat().st_size}

    def verify_recovery(self, data):
        work = self.work(data)
        m.require(m.sha256(work / 'recovery.tar') == data['recoverySHA256']
                  and m.sha256(work / 'state.json') == data['stateSHA256'], 'local recovery state changed')
        with tempfile.TemporaryDirectory(prefix='verify-', dir=work) as directory:
            manifest, manifest_hash = payload.verify(work / 'recovery.tar', Path(directory))
        m.require(payload.receipt(manifest, manifest_hash, data['receipt']['archiveSHA256']) == data['receipt'], 'recovery envelope differs from copied archive')
        for name, spec in manifest['components'].items():
            m.require(payload.describe(work / name) == spec, 'local recovery component changed')
        for name, checksum in data['targetFiles'].items():
            m.require(m.sha256(work / 'target' / name) == checksum, 'target inputs changed after preparation')
        m.require(m.sha256(work / 'source-bundle.tar.gz') == data['sourceBundleSHA256'], 'source recovery bundle changed')

    def start_cluster(self):
        from upgrade_transaction import permit
        permit(self.journal)
        m.run(['/bin/systemctl', 'daemon-reload'])
        self.service('start', 'k3s')
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                self.kube('wait', '--for=condition=Ready', 'node', self.journal.data['plan']['identity']['nodeName'], '--timeout=10s')
                return
            except m.MaintenanceError: time.sleep(2)
        raise m.MaintenanceError('cluster startup timed out')

    def apply(self, data):
        work = self.work(data)
        self.start_cluster()
        self.import_workloads(data)
        self.import_images(work / 'source', data['source'])
        self.import_images(work / 'target', data['target'])
        for name in ('maintenance.py', 'recovery.py', 'home.py'):
            m.atomic(m.TOOLS / name, (Path(__file__).parent / name).read_bytes(), 0o644)
        image = data['target']['images']['platform']
        # Original user values remain frozen; no defaults-based profile rebuild,
        # setup renewal, CA rotation, --atomic or automatic Helm rollback occurs.
        self.helm('upgrade', 'platform', work / 'target/platform-chart.tgz', '-n', 'platform-system',
                  '--values', work / 'source-values.json', '--set', 'upgradeHold=true',
                  '--set-string', 'image.repository=' + image.split('@')[0],
                  '--set-string', 'image.digest=' + image.split('@')[1], '--set', 'image.pullPolicy=Never',
                  '--wait', '--timeout', '180s')
        m.atomic(m.STATE / 'release.env', (work / 'target/release.env').read_bytes())
        m.atomic(m.STATE / 'release.json', (work / 'target/release.json').read_bytes())

    def verify_held(self, data, target):
        plan = data['plan']; expected = data['target'] if target else data['source']
        m.require(business_state(plan) == json.loads((self.work(data) / 'state.json').read_text()), 'business data or TLS/configuration identity changed')
        for d in plan['deployments']:
            current = self.kube('-n', d['namespace'], 'get', 'deployment', d['name'], '-o', 'json')
            m.require(current['metadata']['uid'] == d['uid'], 'Deployment identity changed during upgrade')
            if d['name'] != 'platform' or d['namespace'] != 'platform-system':
                m.require(current['spec']['replicas'] == 0, 'workload writer escaped the upgrade hold')
        broker = self.kube('-n', 'platform-system', 'get', 'deployment', 'platform', '-o', 'json')
        m.require(broker['spec']['template']['spec']['containers'][0]['image'] == expected['images']['platform'], 'broker image differs')
        for v in plan['volumes']:
            claim = self.kube('-n', v['namespace'], 'get', 'pvc', v['name'], '-o', 'json')
            m.require(claim['metadata']['uid'] == v['uid'], 'PVC identity changed')
        self.probe_broker(data, target)

    def probe_broker(self, data, target):
        pods = self.kube('-n', 'platform-system', 'get', 'pods', '-l', 'app.kubernetes.io/name=platform', '-o', 'json')['items']
        pods = [p for p in pods if not p['metadata'].get('deletionTimestamp') and p['status'].get('phase') == 'Running']
        m.require(len(pods) == 1, 'broker process is unavailable')
        name = pods[0]['metadata']['name']
        root = '/api/v1/namespaces/platform-system/pods/' + name + ':8080/proxy'
        health = self.kube('get', '--raw', root + '/healthz')
        m.require(health.get('status') == 'ok', 'broker health check failed')
        if target:
            ready = self.kube('get', '--raw', root + '/readyz')
            m.require(ready.get('status') == 'ready' and ready.get('cluster') == 'available', 'held target is not ready')
        request = Path(data['plan']['database']).parent / '.maintenance/request'
        m.require(json.loads(request.read_text()) == 'upgrade-' + data['id'][:24], 'mutation fence changed')

    def verify_target(self, data): self.verify_held(data, True)
    def verify_source(self, data): self.verify_held(data, False)

    def restore(self, data):
        work = self.work(data); plan = data['plan']
        self.stop_all(plan)
        # Repeated recovery restarts from the same verified immutable snapshot.
        # It is valid only before a durable target/source decision.
        snapshot = work / 'payload.tar'
        m.inspect_payload(snapshot, plan['identity'], snapshot.stat().st_size)
        for root in [m.STATE, m.SERVER] + [Path(v['path']) for v in plan['volumes'] if v['path']]:
            m.require(not root.is_symlink(), 'recovery root is a symlink')
            if root.exists(): shutil.rmtree(root)
        m.extract_payload(snapshot, plan, revoke_sessions=False)
        with tarfile.open(work / 'tools.tar') as archive:
            for entry in archive:
                m.require(entry.name in payload.TOOL_NAMES and entry.isfile(), 'unexpected source helper')
                m.atomic(m.TOOLS / entry.name, archive.extractfile(entry).read(), entry.mode & 0o777)
        # Reestablish the fence before any restored broker can start. Snapshot
        # creation excludes runtime .maintenance files by design.
        self.write_fence(plan, data['id'])
        m.require(business_state(plan) == json.loads((work / 'state.json').read_text()), 'restored state differs from recovery point')
        self.start_cluster()
        self.import_workloads(data)
        self.import_images(work / 'source', data['source'])
        broker = next(d for d in plan['deployments'] if d['namespace'] == 'platform-system' and d['name'] == 'platform')
        self.scale(broker, 1)
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try: self.probe_broker(data, False); return
            except m.MaintenanceError: time.sleep(2)
        raise m.MaintenanceError('source broker did not recover')

    def write_fence(self, plan, operation):
        path = Path(plan['database']).parent / '.maintenance'
        path.mkdir(mode=0o770, exist_ok=True); os.chown(path, 0, 65532); path.chmod(0o770)
        m.atomic(path / 'request', json.dumps('upgrade-' + operation[:24]).encode(), 0o644)

    def cancel(self, data):
        # No replacement was attempted; retain the current source, not a stale
        # snapshot. Actual source resumption follows the durable source decision.
        m.require(self.identity() == data['plan']['identity'], 'source identity changed before replacement')

    def import_workloads(self, data):
        archive = self.work(data) / 'workloads.oci.tar'
        m.run([m.TOOLS / 'ctr', '-n', 'k8s.io', 'images', 'import', '--local', '--digests', archive], timeout=3600)

    def finish(self, data):
        self.start_cluster()
        if data.get('recoverySHA256'):
            self.import_workloads(data)
        if data['outcome'] == 'target':
            self.helm('upgrade', 'platform', self.work(data) / 'target/platform-chart.tgz', '-n', 'platform-system',
                      '--reuse-values', '--set', 'upgradeHold=false', '--wait', '--timeout', '180s')
        if data.get('untouched'):
            self.resume_unmodified(data['plan'])
        else:
            self.resume(data['plan'])

    def cleanup(self, data):
        if data.get('work'): shutil.rmtree(self.work(data))
