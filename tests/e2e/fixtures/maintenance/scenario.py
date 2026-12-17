"""Linux recovery workflow sandbox: actual age, SQLite, files and process death.

The host adapter models service control. Actual K3s HTTP fencing has a separate
real-cluster case; native systemd/reboot/replacement media are release gates.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0,'/installer')
import maintenance as m
import monitored

IDENTITY={'platformVersion':'0.0.1','platformCommit':'a'*40,'k3sVersion':'v1.36.5+k3s1',
          'architecture':'amd64','nodeName':'owned-sandbox','installationID':'123456abcdef'}


def database(path, sql):
    path.parent.mkdir(parents=True,exist_ok=True)
    with contextlib.closing(sqlite3.connect(path)) as db: db.executescript(sql);db.commit()


class FileHost:
    def __init__(self, base): self.base=base;self.running=True;self.plan=None
    def identity(self):return self.plan['identity']
    def inventory(self):return self.plan
    def quiesce(self,plan):self.running=False
    def assert_stopped(self):assert not self.running
    def stop_all(self,plan):self.running=False
    def resume_unmodified(self,plan):self.running=True
    def resume(self,plan):
        assert Path(plan['database']).is_file()
        self.running=True;self.plan=plan


def setup(host, target=False):
    root=host.base;root.mkdir()
    m.STATE=root/'etc/platform';m.SERVER=root/'server';m.STORAGE=root/'storage'
    m.HOST_PATHS=(str(m.STATE).lstrip('/'),)
    m.STATE.mkdir(parents=True);(m.STATE/'ca.key').write_bytes(b'private fixture CA key')
    (m.STATE/'ca.key').chmod(0o600)
    (m.STATE/'owner').write_text('piotrek1459/k8s-internal-platform\n')
    (m.STATE/'release.env').write_text('PLATFORM_VERSION=0.0.1\nPLATFORM_COMMIT='+IDENTITY['platformCommit']+'\n')
    (m.STATE/'maintenance-identity.json').write_text(json.dumps({'installationID':'fedcba654321' if target else '123456abcdef'}))
    uid=str(uuid.uuid4());vol=m.STORAGE/('pvc-'+uid+'_platform-system_platform-metadata');vol.mkdir(parents=True)
    db=vol/'platform.db'
    database(db,'CREATE TABLE administrators(id); CREATE TABLE applications(id); CREATE TABLE secrets(id); CREATE TABLE registry_credentials(id); CREATE TABLE sessions(id); CREATE TABLE machine_tokens(id,revoked_at); CREATE TABLE schema_migrations(name); INSERT INTO schema_migrations VALUES("0001"); CREATE TABLE operations(state);'+('' if target else "INSERT INTO administrators VALUES('admin');INSERT INTO sessions VALUES('old-session');INSERT INTO machine_tokens VALUES('active',NULL),('revoked','original-time');"))
    appuid=str(uuid.uuid4());app=m.STORAGE/('pvc-'+appuid+'_platform-apps_data');app.mkdir()
    database(app/'notes.db',"CREATE TABLE notes(value);INSERT INTO notes VALUES('before backup');")
    (app/'upload.bin').write_bytes(bytes(range(256))*100)
    database(m.SERVER/'db/state.db',"CREATE TABLE state(value);INSERT INTO state VALUES('cluster snapshot');")
    (m.SERVER/'token').write_text('private fixture server token')
    ident={**IDENTITY,'installationID':'fedcba654321' if target else '123456abcdef'}
    host.plan={'identity':ident,'deployments':[{'namespace':'platform-system','name':'platform','uid':'broker-uid','replicas':1}],
               'volumes':[{'namespace':'platform-system','name':'platform-metadata','uid':uid,'path':str(vol),'pvUID':str(uuid.uuid4())}],
               'database':str(db),'schemas':['0001'],'charts':[],'capturedAt':None,'home':None,'agent':None}
    if not target:
        host.plan['volumes'].append({'namespace':'platform-apps','name':'data','uid':appuid,'path':str(app),'pvUID':str(uuid.uuid4())})
        resources={k:str(uuid.uuid4()) for k in ('deployment','configuration','service','account','role','binding','clusterRole','clusterBinding','class','tls')}
        public={'configuration':{'schemaVersion':1,'stage':'foundation','installationID':ident['installationID'],
            'appsNamespace':'platform-apps','tlsSecretName':'platform-public-tls','image':'docker.io/library/traefik@sha256:'+'a'*64},
            'resources':resources,'certificateSHA256':hashlib.sha256(b'public leaf fixture').hexdigest()}
        host.plan['publicGateway']=public
        host.plan['deployments'].append({'namespace':'platform-system','name':'platform-public','uid':resources['deployment'],'replicas':1})
        # Models public Kubernetes configuration/Secret state in the server
        # component, not a native Kine resource encoding or a physical restore.
        (m.SERVER/'public-foundation.json').write_text(json.dumps({'snapshot':public,'leafKey':'private public-gateway leaf fixture'}))
    else:shutil.rmtree(app)
    return app


def scenario(with_monitoring):
    with tempfile.TemporaryDirectory() as work:
        work=Path(work);operator=work/'off-device';operator.mkdir(mode=0o700)
        private=operator/'identity';subprocess.run(['/usr/bin/age-keygen','-o',str(private)],capture_output=True,check=True)
        recipient=subprocess.check_output(['/usr/bin/age-keygen','-y',str(private)],text=True).strip()
        host=FileHost(work/'source');app=setup(host)
        if with_monitoring:
            monitored.add_profile(host.plan)
        # Real kubelet-style group inheritance and Kine's live runtime socket.
        for v in host.plan['volumes']:
            path=Path(v['path']);os.chown(path,0,65532 if v['namespace']=='platform-system' else 2000);path.chmod(0o2770)
        uploads=app/'uploads';uploads.mkdir();os.chown(uploads,65532,2000);uploads.chmod(0o3770);(uploads/'inherited.bin').write_bytes(b'inherited upload')
        os.chown(uploads/'inherited.bin',65532,2000)
        listener=socket.socket(socket.AF_UNIX);listener.bind(str(m.SERVER/'kine.sock'))
        journal=m.Journal(work/'journal');engine=m.Engine(host,journal)
        # Service seam only; Go barrier is exercised in the real-cluster test.
        m.fence=lambda plan, op:None
        result=engine.backup(operator/'backup.age',recipient)
        assert result['state']=='complete' and host.running
        assert b'private fixture server token' not in (operator/'backup.age').read_bytes()
        assert result['sha256']==m.sha256(operator/'backup.age')
        # A wrong key fails actual authenticated decryption, leaving source intact.
        wrong=operator/'wrong-key';subprocess.run(['/usr/bin/age-keygen','-o',str(wrong)],capture_output=True,check=True)
        bad=subprocess.run(['/usr/bin/age','-d','-i',str(wrong),str(operator/'backup.age')],capture_output=True)
        assert bad.returncode!=0 and (m.STATE/'ca.key').is_file()
        payload=operator/'payload.tar'
        with payload.open('wb') as out:subprocess.run(['/usr/bin/age','-d','-i',str(private),str(operator/'backup.age')],stdout=out,stderr=subprocess.PIPE,check=True)
        payload.chmod(0o600)
        assert b'AGE-SECRET-KEY-' not in payload.read_bytes()
        # An interrupted backup must never publish a partial public artifact.
        pid=os.fork()
        if pid==0:
            def crash_pack(*args):os.kill(os.getpid(),signal.SIGKILL)
            m.pack=crash_pack
            engine.backup(operator/'interrupted.age',recipient)
            os._exit(5)
        _,status=os.waitpid(pid,0);assert os.WIFSIGNALED(status)
        journal.close();journal=m.Journal(work/'journal');host.running=False;engine=m.Engine(host,journal)
        assert journal.data['phase']=='copying' and not (operator/'interrupted.age').exists()
        engine.resume();assert host.running and journal.data['phase']=='complete'
        source_plan=json.loads(json.dumps(host.plan));old_upload=hashlib.sha256((app/'upload.bin').read_bytes()).hexdigest()
        # Post-backup writes must not appear at the restored recovery point.
        with contextlib.closing(sqlite3.connect(app/'notes.db')) as db:db.execute("INSERT INTO notes VALUES('after backup')");db.commit()
        monitored.change_stores(host.plan)
        listener.close();shutil.rmtree(host.base)
        setup(host,target=True)
        # Corrupt input fails before fencing/replacing the fresh target.
        bad_payload=operator/'corrupt.tar'
        raw=bytearray(payload.read_bytes())
        import tarfile
        with tarfile.open(payload) as envelope: offset=envelope.getmember('host.tar').offset_data
        raw[offset+512]^=1;bad_payload.write_bytes(raw);bad_payload.chmod(0o600)
        try:engine.restore(bad_payload,'123456abcdef','fedcba654321',1024**3)
        except m.InvalidBackup:pass
        else:raise AssertionError('corrupt payload accepted')
        assert host.running and journal.data['phase']=='complete'
        # A hash-consistent payload cannot materialize the runtime socket path
        # as a regular file. Refuse it before changing the unused target.
        with tarfile.open(payload) as envelope:
            entries={entry.name:envelope.extractfile(entry).read() for entry in envelope}
        member=io.BytesIO()
        with tarfile.open(fileobj=io.BytesIO(entries['k3s.tar'])) as original,tarfile.open(fileobj=member,mode='w') as rewritten:
            for entry in original:
                rewritten.addfile(entry,original.extractfile(entry) if entry.isfile() else None)
            reserved=tarfile.TarInfo(str(m.SERVER/'kine.sock').lstrip('/'));reserved.size=3
            rewritten.addfile(reserved,io.BytesIO(b'IPC'))
        entries['k3s.tar']=member.getvalue();manifest=json.loads(entries['manifest.json'])
        manifest['components']['k3s.tar']={'bytes':len(entries['k3s.tar']),'sha256':hashlib.sha256(entries['k3s.tar']).hexdigest()}
        entries['manifest.json']=json.dumps(manifest).encode();reserved_payload=operator/'reserved-runtime.tar'
        with tarfile.open(reserved_payload,mode='w') as rewritten:
            for name,data in entries.items():
                entry=tarfile.TarInfo(name);entry.size=len(data);rewritten.addfile(entry,io.BytesIO(data))
        reserved_payload.chmod(0o600)
        try:engine.restore(reserved_payload,'123456abcdef','fedcba654321',1024**3)
        except m.MaintenanceError:pass
        else:raise AssertionError('runtime socket path accepted as restored data')
        assert host.running and journal.data['phase']=='complete'
        if with_monitoring:
            # Even an unregistered directory on an otherwise unused target
            # must survive a refused restore. Remove only this test marker.
            occupied = Path(source_plan['volumes'][-1]['path'])
            occupied.mkdir()
            marker = occupied / 'foreign'
            marker.write_bytes(b'keep')
            try: engine.restore(payload, '123456abcdef', 'fedcba654321', 1024**3)
            except m.monitoring.InvalidProfile: pass
            else: raise AssertionError('occupied monitoring path accepted')
            assert host.running and journal.data['phase'] == 'complete' and marker.read_bytes() == b'keep'
            marker.unlink()
            occupied.rmdir()
        # A populated fresh target must fail before any replacement.
        with contextlib.closing(sqlite3.connect(host.plan['database'])) as db:db.execute("INSERT INTO administrators VALUES('conflict')");db.commit()
        try:engine.restore(payload,'123456abcdef','fedcba654321',1024**3)
        except m.MaintenanceError:pass
        else:raise AssertionError('occupied target accepted')
        assert (m.STATE/'ca.key').read_bytes()==b'private fixture CA key'
        with contextlib.closing(sqlite3.connect(host.plan['database'])) as db:db.execute('DELETE FROM administrators');db.commit()
        # Kill the actual orchestrator after durable restoring phase. Parent
        # reopens the locked journal and resumes from its retained private payload.
        pid=os.fork()
        if pid==0:
            def crash_extract(*args):
                m.STATE.mkdir(parents=True,exist_ok=True)
                (m.STATE/'partial').write_text('interrupted replacement')
                os.kill(os.getpid(),signal.SIGKILL)
            m.extract_payload=crash_extract
            engine.restore(payload,'123456abcdef','fedcba654321',1024**3)
            os._exit(5)
        _,status=os.waitpid(pid,0);assert os.WIFSIGNALED(status) and os.WTERMSIG(status)==signal.SIGKILL
        journal.close();journal=m.Journal(work/'journal');host.running=False;engine=m.Engine(host,journal)
        assert journal.data['phase']=='restoring' and not m.boot_allowed(journal.directory)
        assert (m.STATE/'partial').exists() and not (m.STATE/'ca.key').exists()
        engine.resume();assert journal.data['phase']=='complete' and host.running
        assert host.identity()['installationID']=='123456abcdef'
        if with_monitoring:
            monitored.verify_stores(host.plan)
        else:
            assert 'monitoring' not in host.plan and not (m.STATE / m.monitoring.RECEIPT).exists()
        with contextlib.closing(sqlite3.connect(source_plan['database'])) as db:
            assert db.execute('SELECT count(*) FROM sessions').fetchone()[0]==0
            assert db.execute('SELECT count(*) FROM machine_tokens WHERE revoked_at IS NULL').fetchone()[0]==0
            assert db.execute("SELECT revoked_at FROM machine_tokens WHERE id='revoked'").fetchone()[0]=='original-time'
            assert db.execute('SELECT count(*) FROM administrators').fetchone()[0]==1
        with contextlib.closing(sqlite3.connect(app/'notes.db')) as db:assert db.execute('SELECT value FROM notes').fetchall()==[('before backup',)]
        assert hashlib.sha256((app/'upload.bin').read_bytes()).hexdigest()==old_upload
        assert (m.SERVER/'token').read_text()=='private fixture server token'
        public=json.loads((m.SERVER/'public-foundation.json').read_text())
        assert public['snapshot']==source_plan['publicGateway']==host.plan['publicGateway']
        assert public['leafKey']=='private public-gateway leaf fixture'
        assert next(d for d in host.plan['deployments'] if d['name']=='platform-public')['uid']==public['snapshot']['resources']['deployment']
        assert not (m.SERVER/'kine.sock').exists()
        assert app.stat().st_mode&0o7777==0o2770
        assert uploads.stat().st_mode&0o7777==0o3770 and (uploads/'inherited.bin').read_bytes()==b'inherited upload'
        assert (app.stat().st_uid,app.stat().st_gid)==(0,2000)
        assert (uploads.stat().st_uid,uploads.stat().st_gid)==(65532,2000)
        assert ((uploads/'inherited.bin').stat().st_uid,(uploads/'inherited.bin').stat().st_gid)==(65532,2000)
        assert (m.STATE/'ca.key').stat().st_mode&0o777==0o600
        assert not list((work/'journal').glob('staging-*'))
        journal.close()
        return {'passed':True,'actualAgeEncryption':True,'wrongKeyRefused':True,'sourceRemoved':True,
              'occupiedTargetRefused':True,'corruptPayloadRefusedBeforeMutation':True,'interruptedBackupUnpublished':True,'actualSIGKILLResumed':True,'sessionsRevoked':True,'machineTokensRevoked':True,'postBackupWritesAbsent':True,
              'fileHashesRetained':True,'privateStagingCleaned':True,'kineRuntimeSocketExcluded':True,'directoryGroupInheritanceRetained':True,'runtimeSocketRestoreRefused':True,'publicGatewaySnapshotRestored':True,'monitoringStoresRestored':with_monitoring,'serviceBoundary':'modeled; native acceptance required','backupDestination':'separate sandbox directory; physical off-device validation pending'}


if __name__ == '__main__':
    lightweight = scenario(False)
    assert lightweight['passed'] and not lightweight['monitoringStoresRestored']
    enabled = scenario(True)
    print(json.dumps({**enabled, 'lightweightRestore': True, 'occupiedStoreRefused': True}))
