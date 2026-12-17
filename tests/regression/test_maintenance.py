"""Maintenance journal, archive ownership and interruption regressions."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'installer'))
import maintenance as m


class MaintenanceTests(unittest.TestCase):
    def test_journal_lock_conflict_atomic_phase_and_reopen(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'journal';j=m.Journal(path)
            with self.assertRaises(m.MaintenanceError):m.Journal(path)
            j.begin('backup',{'identity':{'installationID':'test'}})
            with self.assertRaises(m.MaintenanceError):j.begin('backup',{})
            j.save(phase='copying');j.close()
            j=m.Journal(path);self.assertEqual(j.data['phase'],'copying');self.assertEqual(j.path.stat().st_mode&0o777,0o600)
            j.save(phase='complete');j.begin('backup',{});j.close()

    def test_private_journal_directory_and_link_refusal(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);directory=root/'unsafe';directory.mkdir()
            directory.chmod(0o755)  # Exercise the unsafe mode even under a private umask.
            with self.assertRaises(m.MaintenanceError):m.Journal(directory)
            link=root/'link';link.symlink_to(directory)
            with self.assertRaises(m.MaintenanceError):m.Journal(link)
            directory.chmod(0o700);(directory/'lock').symlink_to(root/'other')
            with self.assertRaises(OSError):m.Journal(directory)

    def test_component_canonicalizes_internal_file_alias_and_rejects_escape(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);source=root/'data';source.mkdir();(source/'file').write_bytes(b'data');(source/'alias').symlink_to('file')
            archive=root/'component.tar';m.component(archive,[source])
            with tarfile.open(archive) as a:
                self.assertTrue(all(x.isfile() or x.isdir() for x in a))
                self.assertEqual(a.extractfile(str(source/'alias').lstrip('/')).read(),b'data')
            (source/'escape').symlink_to(root/'component.tar')
            with self.assertRaises(m.MaintenanceError):m.component(root/'bad.tar',[source])

    def test_input_refuses_public_symlink_hardlink_and_over_budget(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);source=root/'payload';source.write_bytes(b'content');stage=root/'stage';stage.mkdir()
            source.chmod(0o644)
            with self.assertRaises(m.MaintenanceError):m.input_payload(source,stage,1024)
            source.chmod(0o600);link=root/'link';link.symlink_to(source)
            with self.assertRaises(OSError):m.input_payload(link,stage,1024)
            hard=root/'hard';os.link(source,hard)
            with self.assertRaises(m.MaintenanceError):m.input_payload(source,stage,1024)
            hard.unlink()
            with self.assertRaises(m.MaintenanceError):m.input_payload(source,stage,2)
            self.assertEqual(m.input_payload(source,stage,1024).read_bytes(),b'content')

    def test_boot_fence_phase_policy_and_corrupt_state(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);self.assertTrue(m.boot_allowed(root))
            j=m.Journal(root);j.begin('restore',{})
            for phase,allowed in [('restoring',False),('quiescing',False),('resuming',True),('complete',True)]:
                j.save(phase=phase);self.assertEqual(m.boot_allowed(root,owner=os.geteuid()),allowed)
            j.close()
            (root/'journal.json').write_text('invalid')
            with self.assertRaises((ValueError,m.MaintenanceError)):m.boot_allowed(root,owner=os.geteuid())
            (root/'journal.json').unlink();(root/'journal.json').symlink_to(root/'absent')
            with self.assertRaises(m.MaintenanceError):m.boot_allowed(root,owner=os.geteuid())

    def test_resume_before_quiescence_does_not_restore_stale_replica_intent(self):
        with tempfile.TemporaryDirectory() as t:
            j=m.Journal(Path(t));j.begin('backup',{'database':str(Path(t)/'db')});j.save(untouched=True)
            class Host:
                def resume_unmodified(self,plan):self.resumed=True
                def resume(self,plan):raise AssertionError('stale replica intent replayed')
            host=Host();m.Engine(host,j).resume();self.assertTrue(host.resumed);self.assertEqual(j.data['phase'],'complete');j.close()

    def test_restore_cannot_abort_after_replacement_started(self):
        with tempfile.TemporaryDirectory() as t:
            j=m.Journal(Path(t));j.begin('restore',{});j.save(phase='restoring')
            with self.assertRaises(m.MaintenanceError):m.Engine(None,j).abort()
            j.close()

    def test_publication_never_overwrites_an_existing_checksum(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/'checksum';path.write_bytes(b'original')
            with self.assertRaises(FileExistsError):m.publish_bytes(path,b'replacement')
            self.assertEqual(path.read_bytes(),b'original')
            path.unlink();m.publish_bytes(path,b'new')
            self.assertEqual(path.read_bytes(),b'new')
            self.assertFalse(list(Path(t).glob('.publish-*')))

    def test_startup_condition_runs_as_root_without_changing_agent_identity(self):
        source=(ROOT/'installer/install.sh').read_text()
        self.assertIn('ExecCondition=+/usr/bin/python3 /usr/local/lib/k8s-internal-platform/maintenance.py boot-check',source)
        self.assertIn('User=kip-network',source)
        self.assertIn('CapabilityBoundingSet=',source)

    def test_host_inventory_refuses_unrecorded_apps_and_claim_identity_drift(self):
        import uuid
        original_path=Path
        for variant in ('valid','unrecorded-app','foreign-nonce','changed-uid','missing-pvc'):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as t:
                root=Path(t);state=root/'state';state.mkdir();server=root/'server';(server/'db').mkdir(parents=True)
                (server/'db/state.db').write_bytes(b'host detection fixture')
                storage=root/'storage';storage.mkdir();proc=root/'proc';proc.mkdir()
                claims=[];pvs={}
                for ns,name,label in [('platform-system','platform-metadata',None),('platform-apps','data-vol-a','vol_a')]:
                    uid=str(uuid.uuid4());path=storage/('pvc-'+uid+'_'+ns+'_'+name);path.mkdir()
                    c={'metadata':{'namespace':ns,'name':name,'uid':uid,'labels':{'platform.local/volume-id':label},'annotations':{'platform.local/creation-nonce':'owned'}},'spec':{'volumeName':uid},'status':{'phase':'Bound'}}
                    pv={'metadata':{'uid':str(uuid.uuid4())},'spec':{'claimRef':{'uid':uid},'storageClassName':'local-path','local':{'path':str(path)}}}
                    claims.append(c);pvs[uid]=pv
                    if ns=='platform-system':database=path/'platform.db'
                app={'metadata':{'namespace':'platform-apps','name':'app-app-aaa','uid':'deployment','labels':{'platform.local/app-id':'app_aaa'}},'spec':{'replicas':1}}
                with contextlib.closing(sqlite3.connect(database)) as db:
                    db.executescript('CREATE TABLE applications(id,deleted); CREATE TABLE volumes(id,pvc_name,pvc_uid,creation_nonce,deleted); CREATE TABLE schema_migrations(name); CREATE TABLE revisions(chart_version,chart_artifact_digest,frozen);')
                    db.execute('INSERT INTO applications VALUES(?,0)',('different' if variant=='unrecorded-app' else 'app_aaa',))
                    db.execute('INSERT INTO volumes VALUES(?,?,?,?,0)',('vol_a','data-vol-a','different' if variant=='changed-uid' else claims[1]['metadata']['uid'],'owned'))
                    db.commit()
                if variant=='foreign-nonce':claims[1]['metadata']['annotations']['platform.local/creation-nonce']='foreign'
                if variant=='missing-pvc':claims.pop()
                class Host(m.Host):
                    def identity(self):return {'nodeName':'test','k3sVersion':'v1'}
                    def kube(self,*args):
                        kind=args[1]
                        if kind=='nodes':return {'items':[{'metadata':{'name':'test'},'status':{'nodeInfo':{'kubeletVersion':'v1'}}}]}
                        if kind=='namespaces':return {'items':[{'metadata':{'name':'platform-system'}}]}
                        if kind=='deployments':return {'items':[app]}
                        if kind=='pvc':return {'items':claims}
                        if kind=='pv':return pvs[args[2]]
                        return {'items':[]}
                def paths(*args):return proc if args==('/proc',) else original_path(*args)
                with patch.multiple(m,STATE=state,SERVER=server,STORAGE=storage),patch.object(m,'Path',side_effect=paths):
                    if variant=='valid':self.assertEqual(len(Host().inventory()['volumes']),2)
                    else:
                        with self.assertRaises(m.MaintenanceError):Host().inventory()

    def test_kine_runtime_socket_is_excluded_but_other_special_files_are_refused(self):
        import socket
        with tempfile.TemporaryDirectory(prefix='kip-', dir='/tmp') as t:
            root=Path(t).resolve();server=root/'server';server.mkdir();(server/'state').write_bytes(b'data')
            with socket.socket(socket.AF_UNIX) as listener, patch.object(m,'SERVER',server):
                listener.bind(str(server/'kine.sock'))
                m.check_space([server],[root])
                m.component(root/'snapshot.tar',[server])
                with tarfile.open(root/'snapshot.tar') as archive:
                    names=archive.getnames()
                    self.assertIn(str(server/'state').lstrip('/'),names)
                    self.assertNotIn(str(server/'kine.sock').lstrip('/'),names)
                with patch.object(m.os,'geteuid',return_value=os.geteuid()+1):
                    with self.assertRaises(m.MaintenanceError):list(m.walk(server,server))
                with socket.socket(socket.AF_UNIX) as foreign:
                    foreign.bind(str(server/'unexpected.sock'))
                    with self.assertRaises(m.MaintenanceError):m.component(root/'bad.tar',[server])
                (server/'unexpected.sock').unlink()
                listener.close();(server/'kine.sock').unlink();(server/'kine.sock').write_bytes(b'not IPC')
                with self.assertRaises(m.MaintenanceError):m.component(root/'regular.tar',[server])
                (server/'kine.sock').unlink();(server/'kine.sock').symlink_to('state')
                with self.assertRaises(m.MaintenanceError):m.component(root/'alias.tar',[server])

    def test_directory_group_inheritance_is_preserved_in_snapshot(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);data=root/'data';data.mkdir();data.chmod(0o2770)
            (data/'uploads').mkdir();(data/'uploads').chmod(0o3770)
            (data/'uploads/file').write_bytes(b'original upload')
            m.component(root/'snapshot.tar',[data])
            with tarfile.open(root/'snapshot.tar') as archive:
                self.assertEqual(archive.getmember(str(data).lstrip('/')).mode,0o2770)
                self.assertEqual(archive.getmember(str(data/'uploads').lstrip('/')).mode,0o3770)
                self.assertEqual(archive.extractfile(str(data/'uploads/file').lstrip('/')).read(),b'original upload')
            for path,mode in ((data/'uploads/file',0o2640),(data/'uploads/file',0o4640),(data,0o4770)):
                path.chmod(mode)
                with self.subTest(path=path,mode=mode),self.assertRaises(m.MaintenanceError):m.component(root/'refused.tar',[data])
                path.chmod(0o2770 if path==data else 0o640)

    def test_external_command_error_contains_no_child_output(self):
        with self.assertRaises(m.MaintenanceError) as error:
            m.run([sys.executable,'-c','import sys;print("PRIVATE-TOKEN",file=sys.stderr);sys.exit(1)'])
        self.assertNotIn('PRIVATE-TOKEN',str(error.exception))


if __name__=='__main__':unittest.main()
