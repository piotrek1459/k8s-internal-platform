"""Durable upgrade decisions and recovery under interruption, without a host reset."""
import copy
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'installer'))
import maintenance as m
import upgrade_transaction as t
import upgrade_host as host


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

    def resume_held(self, data):
        assert data['outcome'] in ('source', 'target') and data['phase'] == 'resuming'
        self.running = True

    def release(self, data):
        assert data['phase'] == 'unfencing'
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

    def test_readonly_status_observes_durable_phase_while_lock_is_held(self):
        self.prepared()
        before = self.j.path.read_bytes()
        result = t.read_status(self.j.directory)
        self.assertEqual(result['state'], 'awaiting-copy')
        self.assertEqual(result['archiveSHA256'], 'a' * 64)
        self.assertNotIn('proof', json.dumps(result))
        self.assertEqual(self.j.path.read_bytes(), before)

    def test_loss_after_first_journal_write_retains_untouched_source_intent(self):
        save = self.j.save
        def lost(**fields):
            save(**fields)
            raise ProcessLost()
        with patch.object(self.j, 'save', side_effect=lost), self.assertRaises(ProcessLost):
            self.engine.prepare(None)
        persisted = json.loads(self.j.path.read_text())
        self.assertEqual(persisted['phase'], 'fencing')
        self.assertIs(persisted['untouched'], True)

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

    def test_loss_after_opening_writes_cannot_replay_old_replica_intent(self):
        receipt = self.prepared(); calls = []
        def resume_held(data): calls.append('restore-original-replicas')
        original_release = self.host.release
        def release(data):
            original_release(data)
            with sqlite3.connect(self.host.plan['database']) as db:
                db.execute("UPDATE state SET value='new-scale-and-revision' WHERE kind='app'")
            raise ProcessLost()
        self.host.resume_held = resume_held; self.host.release = release
        with self.assertRaises(ProcessLost): self.engine.apply(receipt)
        self.assertEqual(self.j.data['phase'], 'unfencing'); latest = self.host.read()
        self.host.release = original_release; self.engine.resume()
        self.assertEqual(calls, ['restore-original-replicas'])
        self.assertEqual(self.host.read(), latest)

    def test_completed_source_decision_also_refuses_a_second_restore(self):
        self.prepared(); self.engine.recover()
        with self.assertRaises(m.MaintenanceError): self.engine.recover()

    def test_second_transaction_cannot_take_the_shared_maintenance_lock(self):
        with self.assertRaises(m.MaintenanceError): m.Journal(self.j.directory)

    def test_upgrade_commands_cannot_resume_or_relabel_m5_maintenance(self):
        self.j.begin('backup', self.host.plan); self.j.save(phase='quiescing')
        for operation in (self.engine.recover, self.engine.resume, lambda: self.engine.apply(self.root / 'absent-receipt')):
            with self.assertRaises(m.MaintenanceError): operation()
            self.assertEqual(self.j.data['kind'], 'backup'); self.assertEqual(self.j.data['phase'], 'quiescing')
        self.assertEqual(self.host.restores, 0)

    def test_completed_upgrade_is_archived_without_blocking_legacy_backup(self):
        self.engine.apply(self.prepared())
        t.finalize(self.j)
        self.assertFalse(self.j.path.exists()); self.assertIsNone(self.j.data)
        self.assertEqual(t.completed(self.j)['outcome'], 'target')
        self.j.begin('backup', self.host.plan)
        self.assertEqual(self.j.data['kind'], 'backup')

    def test_interrupted_legacy_finalization_never_rewinds_new_source_writes(self):
        self.prepared(); self.engine.recover()
        base = self.root / 'systemd'; original = Path
        def paths(value): return base if value == '/etc/systemd/system' else original(value)
        for service in ('k3s', 'platform-network'):
            directory = base / (service + '.service.d'); directory.mkdir(parents=True)
            current = '[Service]\nExecCondition=+/usr/bin/python3 ' + str(t.UPGRADE_TOOLS / 'upgrade_transaction.py') + ' boot-check --service ' + service + '\n'
            (directory / '90-platform-maintenance.conf').write_text(current)
        with patch.object(t, 'Path', side_effect=paths), patch.object(m, 'run', side_effect=RuntimeError('lost before metadata cleanup')):
            with self.assertRaises(RuntimeError): t.finalize(self.j)
        self.assertTrue(self.j.path.exists()); self.assertEqual(self.j.data['phase'], 'complete')
        with sqlite3.connect(self.host.plan['database']) as db: db.execute("UPDATE state SET value='new-source-write' WHERE kind='app'")
        latest = self.host.read(); self.engine.resume()
        with patch.object(t, 'Path', side_effect=paths), patch.object(m, 'run'):
            t.finalize(self.j)
        self.assertEqual(self.host.read(), latest); self.assertFalse(self.j.path.exists())
        for file in base.rglob('90-platform-maintenance.conf'):
            self.assertIn('maintenance.py boot-check', file.read_text())


class UpgradeBootTests(unittest.TestCase):
    def test_zombie_coordinator_is_not_a_valid_startup_permit_owner(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); process = root / '42'; process.mkdir()
            path = process / 'stat'; original = Path
            def paths(value): return root if value == '/proc' else original(value)
            for state in ('Z', 'X', 'S'):
                path.write_text('42 (worker with spaces) ' + state + ' ' + ' '.join(['0'] * 18 + ['123']) + '\n')
                with patch.object(t, 'Path', side_effect=paths):
                    if state == 'S': self.assertEqual(t.process_identity(42), '123')
                    else:
                        with self.assertRaises(ProcessLookupError): t.process_identity(42)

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


class UpgradeImageTests(unittest.TestCase):
    current = 'platform.local/http-demo@sha256:' + 'b' * 64
    retained = 'platform.local/http-demo@sha256:' + 'a' * 64
    source = {'architecture': 'arm64', 'images': {'v1': current}}

    def layout(self, archive, data):
        with tarfile.open(archive, 'w') as stream:
            for name in ('blobs', 'blobs/sha256'):
                entry = tarfile.TarInfo(name)
                entry.type = tarfile.DIRTYPE
                stream.addfile(entry)
            entry = tarfile.TarInfo('index.json')
            entry.size = len(data)
            stream.addfile(entry, io.BytesIO(data))

    def test_pinned_demo_uses_source_bundle_or_exact_older_cache_once(self):
        def export(args, timeout):
            self.assertEqual(args[:-2], [m.TOOLS / 'ctr', '-n', 'k8s.io', 'images', 'export', '--local',
                                         '--platform', 'linux/arm64', '--skip-manifest-json'])
            self.assertEqual(args[-1], self.retained)
            self.layout(args[-2], b'older')
        with tempfile.TemporaryDirectory() as name, patch.object(m, 'run', side_effect=export) as run:
            work = Path(name)
            (work / 'source').mkdir()
            self.layout(work / 'source' / host.IMAGE_FILES['v1'], b'current')
            for ref, content in ((self.current, b'current'), (self.retained, b'older'), (self.retained, b'older')):
                directory = host.recovery_layout(work, self.source, ref)
                self.assertEqual((directory / 'index.json').read_bytes(), content)
            run.assert_called_once()
            self.assertFalse(list(work.rglob('cached.oci.tar')))

    def test_missing_local_digest_stops_before_writers_and_never_uses_registry(self):
        with tempfile.TemporaryDirectory() as name, patch.object(m, 'run', side_effect=m.MaintenanceError('missing')) as run:
            work = Path(name)
            for repository in ('other.example/http-demo', 'platform.local/http-demo-private'):
                self.assertIsNone(host.recovery_layout(work, self.source, repository + '@sha256:' + 'c' * 64))
            with self.assertRaises(m.MaintenanceError):
                host.recovery_layout(work, self.source, 'platform.local/http-demo:v1')
            run.assert_not_called()
            with self.assertRaises(m.MaintenanceError):
                host.recovery_layout(work, self.source, self.retained)
            run.assert_called_once()
            self.assertEqual(list(work.iterdir()), [])

    def test_cache_failure_prevents_import_and_workload_shutdown(self):
        adapter = host.UpgradeHost(None)
        with patch.object(adapter, 'export_workloads', side_effect=m.MaintenanceError('missing')), \
                patch.object(adapter, 'import_workloads') as consume, patch.object(m.Host, 'quiesce') as stop:
            with self.assertRaises(m.MaintenanceError):
                adapter.quiesce({})
            consume.assert_not_called()
            stop.assert_not_called()

    def test_layout_rejects_traversal_and_links(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            for i, (path, kind) in enumerate((('../outside', tarfile.REGTYPE), ('index.json', tarfile.SYMTYPE),
                                               ('blobs/sha256', tarfile.LNKTYPE), ('other', tarfile.DIRTYPE))):
                with self.subTest(path=path):
                    archive = root / 'image.tar'
                    with tarfile.open(archive, 'w') as stream:
                        entry = tarfile.TarInfo(path)
                        entry.type = kind
                        stream.addfile(entry)
                    with self.assertRaises(m.MaintenanceError):
                        host.unpack_layout(archive, root / str(i))
                    self.assertFalse((root / 'outside').exists())


class UpgradeCLITests(unittest.TestCase):
    def test_pending_storage_cannot_race_the_cold_snapshot(self):
        host.bound_storage({'volumes': [{'path': '/owned/pvc', 'pvUID': 'owned-pv'}]})
        for volumes in ([], [{'path': None, 'pvUID': None}],
                        [{'path': '/owned/pvc', 'pvUID': 'owned-pv'}, {'path': None, 'pvUID': None}]):
            with self.assertRaises(m.MaintenanceError): host.bound_storage({'volumes': volumes})

    def test_writable_linked_or_foreign_helper_cannot_be_executed_as_root(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / 'helper'; path.write_text('fixture'); path.chmod(0o644)
            host.owned_tool(path)
            path.chmod(0o664)
            with self.assertRaises(m.MaintenanceError): host.owned_tool(path)
            path.chmod(0o644)
            alias = Path(name) / 'alias'; alias.symlink_to(path)
            with self.assertRaises(m.MaintenanceError): host.owned_tool(alias)
            with patch.object(host.os, 'geteuid', return_value=path.stat().st_uid + 1):
                with self.assertRaises(m.MaintenanceError): host.owned_tool(path)

    def test_missing_qualified_image_cannot_fall_back_to_another_registry(self):
        self.assertEqual(host.image_candidates('private.example/app@sha256:abc'), ['private.example/app@sha256:abc'])
        self.assertEqual(host.image_candidates('localhost:5000/app:v1'), ['localhost:5000/app:v1'])
        self.assertIn('docker.io/library/alpine:3', host.image_candidates('alpine:3'))
        self.assertIn('docker.io/rancher/coredns:v1', host.image_candidates('rancher/coredns:v1'))
        self.assertIn('docker.io/private/app@sha256:abc', host.image_candidates('index.docker.io/private/app@sha256:abc'))
        self.assertEqual(host.credential_host('https://index.docker.io/v1/'), 'docker.io')
        self.assertEqual(host.credential_host('https://private.example:5000'), 'private.example:5000')

    def test_scale_zero_image_can_be_recovered_by_its_uncached_frozen_digest(self):
        reference = 'private.example/app@sha256:' + 'a' * 64
        self.assertEqual(host.recovery_reference(reference, {}), (reference, 'sha256:' + 'a' * 64))
        with self.assertRaises(m.MaintenanceError): host.recovery_reference('private.example/app:mutable', {})
        with self.assertRaises(m.MaintenanceError): host.recovery_reference(reference, {reference: 'sha256:' + 'b' * 64})
        self.assertEqual(host.canonical_image('rancher/coredns:v1'), 'docker.io/rancher/coredns:v1')
        self.assertEqual(host.canonical_image('platform.local/demo@sha256:abc'), 'platform.local/demo@sha256:abc')

    def test_service_wrapper_preserves_arguments_and_owns_child_lifetime(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); working = root / 'working with spaces'; working.mkdir()
            capture = root / 'capture.json'
            runner = root / 'systemd-run'
            runner.write_text('#!' + sys.executable + '\nimport json,os,sys\nfrom pathlib import Path\nPath(os.environ["CAPTURE"]).write_text(json.dumps(sys.argv[1:]))\n')
            runner.chmod(0o700)
            wrapper = root / 'platform-upgrade'
            wrapper.write_bytes(t.WRAPPER.replace(b'/usr/bin/systemd-run', str(runner).encode())); wrapper.chmod(0o700)
            result = subprocess.run([str(wrapper), 'apply', '--receipt', 'private receipt.json'], cwd=working,
                                    env={**os.environ, 'CAPTURE': str(capture), 'SUDO_UID': '1001', 'SUDO_GID': '1002'}, capture_output=True)
            self.assertEqual(result.returncode, 0)
            arguments = json.loads(capture.read_text())
            self.assertIn('--unit=platform-upgrade', arguments)
            self.assertIn('--property=KillMode=control-group', arguments)
            self.assertIn('--property=Restart=no', arguments)
            self.assertIn('--property=WorkingDirectory=' + str(working.resolve()), arguments)
            self.assertIn('--setenv=SUDO_UID=1001', arguments)
            self.assertEqual(arguments[-3:], ['apply', '--receipt', 'private receipt.json'])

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
