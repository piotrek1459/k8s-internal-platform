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
            root=Path(t);directory=root/'unsafe';directory.mkdir(mode=0o755)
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

    def test_external_command_error_contains_no_child_output(self):
        with self.assertRaises(m.MaintenanceError) as error:
            m.run([sys.executable,'-c','import sys;print("PRIVATE-TOKEN",file=sys.stderr);sys.exit(1)'])
        self.assertNotIn('PRIVATE-TOKEN',str(error.exception))


if __name__=='__main__':unittest.main()
