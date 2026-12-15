"""Durable upgrade decisions and recovery under interruption, without a host reset."""
import copy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'installer'))
import maintenance as m
import upgrade_transaction as t


class ProcessLost(BaseException):
    pass


class FileHost:
    """Model services, but use actual SQLite rows and files as recovery state."""
    def __init__(self, root):
        self.root = root; self.fenced = False; self.running = True
        self.fail_target = False; self.fail_recovery = False
        self.restores = 0; self.finish_calls = 0
        self.plan = {'identity': {'platformVersion': '0.2.1'}, 'database': str(root / 'data.db')}
        with sqlite3.connect(self.plan['database']) as db:
            db.execute('CREATE TABLE state(kind PRIMARY KEY,value)')
            db.executemany('INSERT INTO state VALUES(?,?)', [(k, k + '-original') for k in ('admin', 'session', 'history', 'secret', 'credential', 'app')])
        (root / 'upload').write_bytes(b'original-upload')
        (root / 'version').write_text('0.2.1')

    def read(self):
        with sqlite3.connect(self.plan['database']) as db: rows = db.execute('SELECT * FROM state ORDER BY kind').fetchall()
        return rows, (self.root / 'upload').read_bytes(), (self.root / 'version').read_text()

    def preflight(self, inputs): return copy.deepcopy(self.plan)

    def stage(self, inputs, journal):
        return {'target': {'version': '0.2.4'}, 'work': str(self.root / 'snapshot')}

    def fence(self, plan, operation): self.fenced = True
    def recheck(self, data): return copy.deepcopy(self.plan)
    def quiesce(self, plan): self.running = False

    def snapshot(self, data):
        self.snapshot_state = self.read()
        return {'receipt': {'formatVersion': 1, 'archiveSHA256': 'a' * 64, 'proof': 'b' * 64}, 'archiveBytes': 100}

    def verify_recovery(self, data): assert hasattr(self, 'snapshot_state')

    def apply(self, data):
        assert self.fenced and not self.running
        self.running = True
        (self.root / 'version').write_text('0.2.4')
        if self.fail_target:
            with sqlite3.connect(self.plan['database']) as db: db.execute("UPDATE state SET value='target-corruption'")
            (self.root / 'upload').write_bytes(b'changed-by-target')
            raise RuntimeError('private target diagnostics must not be exposed')

    def verify_target(self, data):
        assert self.fenced
        before = self.snapshot_state
        assert self.read()[:2] == before[:2]

    def restore(self, data):
        self.restores += 1; self.running = False
        # Fail after partial replacement; the next recovery must restart from the
        # immutable snapshot rather than declare the partial target successful.
        with sqlite3.connect(self.plan['database']) as db:
            db.execute('DELETE FROM state')
            if self.fail_recovery: raise RuntimeError('injected partial state replacement')
            db.executemany('INSERT INTO state VALUES(?,?)', self.snapshot_state[0])
        (self.root / 'upload').write_bytes(self.snapshot_state[1])
        (self.root / 'version').write_text(self.snapshot_state[2])
        self.running = True

    def verify_source(self, data): assert self.fenced and self.read() == self.snapshot_state
    def cancel(self, data): pass

    def finish(self, data):
        assert data['outcome'] in ('source', 'target') and data['phase'] == 'resuming'
        self.finish_calls += 1; self.fenced = False; self.running = True


class UpgradeDecisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.host = FileHost(self.root)
        self.j = m.Journal(self.root / 'journal'); self.addCleanup(self.j.close)
        self.engine = t.Transaction(self.host, self.j)

    def prepared(self):
        self.engine.prepare(None)
        receipt = self.root / 'receipt.json'
        receipt.write_text(json.dumps(self.j.data['receipt'])); receipt.chmod(0o600)
        return receipt

    def test_prepare_keeps_writers_stopped_and_never_installs_target(self):
        original = self.host.read(); self.prepared()
        self.assertEqual(self.j.data['phase'], 'awaiting-copy')
        self.assertTrue(self.host.fenced); self.assertFalse(self.host.running)
        self.assertEqual(self.host.read(), original)
        self.assertEqual(self.engine.resume()['state'], 'awaiting-copy')

    def test_wrong_public_missing_or_foreign_receipt_cannot_start_replacement(self):
        receipt = self.prepared()
        for value in ({}, {**self.j.data['receipt'], 'proof': 'wrong'}, {**self.j.data['receipt'], 'extra': 1}):
            receipt.write_text(json.dumps(value))
            with self.assertRaises(m.MaintenanceError): self.engine.apply(receipt)
            self.assertEqual(self.j.data['phase'], 'awaiting-copy')
        receipt.write_text(json.dumps(self.j.data['receipt'])); receipt.chmod(0o644)
        with self.assertRaises(m.MaintenanceError): self.engine.apply(receipt)

    def test_success_preserves_accounts_sessions_history_credentials_and_app_files(self):
        before = self.host.read(); receipt = self.prepared()
        result = self.engine.apply(receipt)
        self.assertEqual(result['state'], 'complete'); self.assertEqual(result['outcome'], 'target')
        self.assertEqual(self.host.read()[:2], before[:2]); self.assertEqual(self.host.read()[2], '0.2.4')
        self.assertFalse(self.host.fenced)

    def test_failed_target_restores_actual_database_and_upload_bytes(self):
        before = self.host.read(); receipt = self.prepared(); self.host.fail_target = True
        with self.assertRaisesRegex(m.MaintenanceError, 'source state restored'): self.engine.apply(receipt)
        self.assertEqual(self.host.read(), before); self.assertEqual(self.host.restores, 1)
        self.assertEqual(self.j.data['outcome'], 'source')

    def test_partial_recovery_stays_fenced_and_retries_full_state_restoration(self):
        before = self.host.read(); receipt = self.prepared()
        self.host.fail_target = self.host.fail_recovery = True
        with self.assertRaises(RuntimeError): self.engine.apply(receipt)
        self.assertEqual(self.j.data['phase'], 'recovering'); self.assertTrue(self.host.fenced)
        self.host.fail_recovery = False; self.engine.resume()
        self.assertEqual(self.host.read(), before); self.assertEqual(self.host.restores, 2)

    def test_loss_before_snapshot_resumes_current_source_without_rewinding_accepted_writes(self):
        for phase in ('fencing', 'quiescing', 'snapshotting'):
            with self.subTest(phase=phase):
                self.j.data = None
                self.engine.checkpoint = lambda observed: (_ for _ in ()).throw(ProcessLost()) if observed == phase else None
                if phase == 'fencing':
                    self.j.begin('upgrade', self.host.plan); self.j.save(untouched=True)
                else:
                    with self.assertRaises(ProcessLost): self.engine.prepare(None)
                self.engine.checkpoint = lambda phase: None
                with sqlite3.connect(self.host.plan['database']) as db: db.execute("UPDATE state SET value='admitted-before-stop' WHERE kind='history'")
                current = self.host.read(); self.engine.resume()
                self.assertEqual(self.host.read(), current); self.assertEqual(self.host.restores, 0)

    def test_loss_at_target_or_recovery_boundary_restores_source(self):
        for phase in ('applying', 'verifying', 'recovering', 'recovery-verifying'):
            with self.subTest(phase=phase):
                # Each run gets a completed source transaction and a new snapshot.
                self.host.fail_target = False; receipt = self.prepared(); before = self.host.snapshot_state
                self.j.save(phase=phase)
                with sqlite3.connect(self.host.plan['database']) as db: db.execute("UPDATE state SET value='interrupted-target'")
                (self.root / 'upload').write_bytes(b'interrupted-write')
                self.engine.resume()
                self.assertEqual(self.host.read(), before); self.assertEqual(self.j.data['outcome'], 'source')

    def test_postcommit_resume_never_rewinds_new_writes(self):
        receipt = self.prepared()
        self.engine.checkpoint = lambda phase: (_ for _ in ()).throw(ProcessLost()) if phase == 'committed' else None
        with self.assertRaises(ProcessLost): self.engine.apply(receipt)
        self.engine.checkpoint = lambda phase: None; self.engine.resume()
        with sqlite3.connect(self.host.plan['database']) as db: db.execute("UPDATE state SET value='after-commit' WHERE kind='app'")
        latest = self.host.read()
        with self.assertRaises(m.MaintenanceError): self.engine.recover()
        self.engine.resume(); self.assertEqual(self.host.read(), latest); self.assertEqual(self.host.restores, 0)

    def test_completed_source_decision_also_refuses_a_second_restore(self):
        self.prepared(); self.engine.recover()
        with self.assertRaises(m.MaintenanceError): self.engine.recover()

    def test_second_transaction_cannot_take_the_shared_maintenance_lock(self):
        with self.assertRaises(m.MaintenanceError): m.Journal(self.j.directory)


class UpgradeBootTests(unittest.TestCase):
    def test_dead_or_reused_coordinator_and_reboot_cannot_start_writers(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); j = m.Journal(root / 'work')
            self.addCleanup(j.close); j.begin('upgrade', {})
            permit = root / 'permit'; boot = root / 'boot'; boot.write_text('current-boot')
            original_path = Path
            def paths(value): return boot if value == '/proc/sys/kernel/random/boot_id' else original_path(value)
            value = {'id': j.data['id'], 'boot': 'current-boot', 'pid': 42, 'start': '100'}
            with patch.object(t, 'PERMIT', permit), patch.object(t, 'Path', side_effect=paths), patch.object(t, 'process_identity', return_value='100'):
                for change, allowed in (({}, True), ({'id': 'wrong'}, False), ({'boot': 'previous-boot'}, False), ({'start': 'reused-pid'}, False)):
                    permit.write_text(json.dumps({**value, **change})); permit.chmod(0o600)
                    self.assertEqual(t.boot_allowed('k3s', j.directory, os.geteuid()), allowed)
                    self.assertFalse(t.boot_allowed('platform-network', j.directory, os.geteuid()))
                with patch.object(t, 'process_identity', side_effect=FileNotFoundError):
                    self.assertFalse(t.boot_allowed('k3s', j.directory, os.geteuid()))
                j.save(phase='committed', outcome='target')
                self.assertTrue(t.boot_allowed('platform-network', j.directory, os.geteuid()))

    def test_unknown_phase_missing_decision_and_conflicting_outcome_are_refused(self):
        with tempfile.TemporaryDirectory() as name:
            j = m.Journal(Path(name)); self.addCleanup(j.close); j.begin('upgrade', {})
            for fields in ({'phase': 'unknown'}, {'phase': 'complete'}, {'phase': 'committed', 'outcome': 'source'}):
                value = {**j.data, **fields}
                with self.assertRaises(m.MaintenanceError): t.validate_upgrade_journal(value)


class UpgradeCLITests(unittest.TestCase):
    def test_prepare_requires_complete_recovery_inputs_before_host_checks(self):
        for options in (['--upgrade-prepare'], ['--upgrade-prepare', '--check'],
                        ['--source-bundle', 'source.tar.gz'],
                        ['--upgrade-prepare', '--check-upgrade']):
            result = subprocess.run(['bash', str(ROOT / 'installer/install.sh'), '--version', 'v0.2.4', *options],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn('requires Linux', result.stderr)
            self.assertNotIn('Run the installer with sudo', result.stderr)
            self.assertIn('require', result.stderr)
