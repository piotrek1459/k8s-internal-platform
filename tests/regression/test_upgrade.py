"""Upgrade input compatibility and read-only assessment regressions."""
import copy
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'installer'))
import upgrade as u

BASELINES = json.loads((ROOT / 'release/upgrade-baselines.json').read_text())
IMAGE = BASELINES[1]['images']['platform']


def metadata():
    return copy.deepcopy(BASELINES[1])


def env_text(meta):
    return ''.join(f'{name}={meta[key]}\n' for key, name in u.ENVIRONMENT.items()) + 'PLATFORM_IMAGE=' + IMAGE + '\n'


def inventory(source):
    return {'identity': {'platformVersion': source['version'], 'platformCommit': source['commit'],
                         'architecture': source['architecture'], 'k3sVersion': source['k3s']},
            'schemas': [item['name'] for item in source['upgradeCompatibility']['migrations']],
            'charts': [['0.1.5', 'sha256:' + 'b' * 64]], 'deployments': [{}], 'volumes': [{}]}


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.source = metadata()
        self.target = metadata()
        self.target.update(version='0.2.2', commit='c' * 40)
        self.plan = inventory(self.source)

    def test_compatible_inputs_never_enable_an_upgrade(self):
        result = u.assessment(self.source, self.target, self.plan)
        self.assertEqual(result['assessment'], 'compatible-inputs')
        self.assertFalse(result['upgradeAvailable'])
        self.assertFalse(result['blockers'])
        self.assertNotIn('identity', result['observed'])

    def test_changed_versions_pins_schema_and_execution_are_blocked(self):
        variants = [dict(version='0.2.1'), dict(version='0.1.99'), dict(architecture='amd64'),
                    dict(k3s='v1.36.6+k3s1'), dict(helm='v3.23.0')]
        for change in variants:
            with self.subTest(change=change):
                target = copy.deepcopy(self.target); target.update(change)
                self.assertEqual(u.assessment(self.source, target, self.plan)['assessment'], 'blocked')
        for field in ('migrations', 'applicationExecution'):
            target = copy.deepcopy(self.target)
            target['upgradeCompatibility'][field] = [] if field == 'migrations' else 'sha256:' + '0' * 64
            self.assertTrue(u.assessment(self.source, target, self.plan)['blockers'])

    def test_live_inventory_drift_and_missing_frozen_chart_identity_are_blocked(self):
        for key in ('platformVersion', 'platformCommit', 'architecture', 'k3sVersion'):
            with self.subTest(key=key):
                plan = copy.deepcopy(self.plan); plan['identity'][key] = 'different'
                self.assertTrue(u.assessment(self.source, self.target, plan)['blockers'])
        for patch in ({'schemas': []}, {'charts': [['0.1.5', '']]}, {'charts': [[None, None]]}):
            plan = copy.deepcopy(self.plan); plan.update(patch)
            self.assertTrue(u.assessment(self.source, self.target, plan)['blockers'])

    def test_contract_rejects_malformed_duplicate_and_unknown_formats(self):
        changes = [{'formatVersion': True}, {'formatVersion': 2}, {'extra': 'unknown'},
                   {'migrations': []}, {'applicationExecution': 'unverified'}]
        migration = self.source['upgradeCompatibility']['migrations'][0]
        changes += [{'migrations': [migration, migration]},
                    {'migrations': [dict(migration, name='../escape.sql')]},
                    {'migrations': [dict(migration, sha256='wrong')]}]
        for change in changes:
            with self.subTest(change=change):
                meta = metadata(); meta['upgradeCompatibility'].update(change)
                with self.assertRaises(ValueError):
                    u.validate_metadata(meta, dict(line.split('=', 1) for line in env_text(meta).splitlines()))

    def test_fingerprints_are_deterministic_and_include_real_migration_content(self):
        contract = u.build_contract(ROOT)
        self.assertEqual(contract, u.build_contract(ROOT))
        prior = self.source['upgradeCompatibility']
        self.assertEqual(contract, {**prior, 'migrations': prior['migrations'] + [u.TOKEN_MIGRATION]})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            import shutil
            shutil.copytree(ROOT / 'broker', root / 'broker', ignore=shutil.ignore_patterns('ui_dist'))
            original = u.build_contract(root)
            path = root / 'broker/internal/store/migrations/0001_initial.sql'
            path.write_bytes(path.read_bytes() + b'\n-- changed migration\n')
            self.assertNotEqual(u.build_contract(root)['migrations'], original['migrations'])
            path = root / 'broker/internal/helm/chart/values.yaml'
            path.write_bytes(path.read_bytes() + b'\n# changed chart\n')
            self.assertNotEqual(u.build_contract(root)['applicationExecution'], original['applicationExecution'])


class InstalledAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'; self.state.mkdir(mode=0o700)
        self.work = self.root / 'maintenance'
        self.bundle = self.root / 'bundle'; self.bundle.mkdir()
        self.source = metadata(); self.target = metadata(); self.target.update(version='0.2.2', commit='c' * 40)
        (self.state / 'release.env').write_text(env_text(self.source))
        (self.bundle / 'release.env').write_text(env_text(self.target))
        (self.bundle / 'release.json').write_text(json.dumps(self.target))
        self.plan = inventory(self.source); self.plan['database'] = str(self.root / 'metadata/platform.db')
        outer = self
        class Host:
            def inventory(self): return copy.deepcopy(outer.plan)
            def kube(self, *args):
                if args[1] == '--raw': return outer.ready
                return outer.deployment
        self.host = Host()
        self.deployment = {'spec': {'template': {'spec': {'containers': [{'image': IMAGE}]}}},
                           'status': {'readyReplicas': 1}}
        self.ready = {'status': 'ready', 'cluster': 'available'}

    def inspect(self):
        return u.inspect_host(self.bundle, '0.2.2', 'arm64', BASELINES, self.host, self.state, self.work)

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): (p.stat().st_mode, p.read_bytes() if p.is_file() else None)
                for p in self.root.rglob('*')}

    def test_reviewed_legacy_source_is_checked_without_host_file_changes(self):
        before = self.snapshot()
        result = self.inspect()
        self.assertEqual(result['sourceProvenance'], 'reviewed-legacy-source')
        self.assertEqual(result['assessment'], 'compatible-inputs')
        self.assertEqual(before, self.snapshot())
        self.assertFalse(self.work.exists())

    def home_layout(self, profile='home-https'):
        self.state.chmod(0o750)
        home = self.state / 'home.json'
        home.write_text(json.dumps({'profile': profile})); home.chmod(0o640)
        return SimpleNamespace(gr_gid=self.state.stat().st_gid)

    def test_actual_home_credentials_layout_is_accepted_without_file_changes(self):
        import home
        for profile in ('home-http', 'home-https'):
            with self.subTest(profile=profile):
                config = {'profile': profile}
                (self.state / 'home.json').write_text(json.dumps(config))
                group = SimpleNamespace(gr_gid=self.state.stat().st_gid)
                kube = SimpleNamespace(base=['fixture-kubectl'], get=lambda *a: {'data': {'token': 'Zml4dHVyZS10b2tlbg=='}})
                cluster = {'clusters': [{'cluster': {'server': 'https://127.0.0.1:6443'}}]}
                with patch.object(home, 'owned'), patch.object(home, 'run', return_value=json.dumps(cluster)), \
                        patch.object(home.os, 'chown'), patch.object(home.grp, 'getgrnam', return_value=group):
                    # Run the real permission producer. Only host user ownership
                    # and the Kubernetes credential request are modeled here.
                    home.credentials(config, self.state, kube)
                    before = self.snapshot()
                    result = self.inspect()
                    self.assertEqual(result['assessment'], 'compatible-inputs')
                    self.assertFalse(result['upgradeAvailable'])
                    self.assertEqual(before, self.snapshot())

    def test_writable_or_public_state_directory_is_rejected(self):
        group = self.home_layout()
        for mode in (0o770, 0o755, 0o775, 0o707, 0o777, 0o2750):
            with self.subTest(mode=oct(mode)), patch.object(u.grp, 'getgrnam', return_value=group):
                self.state.chmod(mode)
                with self.assertRaisesRegex(ValueError, 'unsafe installation state directory'): self.inspect()

    def test_home_group_access_requires_the_owned_service_group(self):
        group = self.home_layout()
        with patch.object(u.grp, 'getgrnam', return_value=SimpleNamespace(gr_gid=group.gr_gid + 1)):
            with self.assertRaisesRegex(ValueError, 'unexpected group'): self.inspect()
        with patch.object(u.grp, 'getgrnam', side_effect=KeyError('missing')):
            with self.assertRaisesRegex(ValueError, 'service group is missing'): self.inspect()

    def test_home_group_access_requires_a_regular_private_home_configuration(self):
        group = self.home_layout(); path = self.state / 'home.json'
        with patch.object(u.grp, 'getgrnam', return_value=group):
            for mode in (0o660, 0o644, 0o666, 0o604):
                with self.subTest(mode=oct(mode)):
                    path.chmod(mode)
                    with self.assertRaisesRegex(ValueError, 'unsafe home configuration'): self.inspect()
            path.unlink(); path.symlink_to(self.bundle / 'release.json')
            with self.assertRaisesRegex(ValueError, 'unsafe home configuration'): self.inspect()
            path.unlink()
            with self.assertRaises(OSError): self.inspect()

    def test_home_group_access_requires_a_managed_home_profile(self):
        for profile in ('ssh-only', 'unknown', None):
            with self.subTest(profile=profile):
                group = self.home_layout(profile)
                with patch.object(u.grp, 'getgrnam', return_value=group):
                    with self.assertRaisesRegex(ValueError, 'managed home profile'): self.inspect()

    def test_state_directory_symlink_is_rejected(self):
        link = self.root / 'state-alias'; link.symlink_to(self.state, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'unsafe installation state directory'):
            u.inspect_host(self.bundle, '0.2.2', 'arm64', BASELINES, self.host, link, self.work)

    def test_new_installed_metadata_is_preferred_and_its_identity_is_checked(self):
        path = self.state / 'release.json'; path.write_text(json.dumps(self.source)); path.chmod(0o600)
        self.assertEqual(self.inspect()['sourceProvenance'], 'installed-release-metadata')
        source = metadata(); source['commit'] = 'f' * 40
        path.write_text(json.dumps(source))
        with self.assertRaisesRegex(ValueError, 'differs from release.env'): self.inspect()

    def test_unknown_legacy_commit_cannot_inherit_version_compatibility(self):
        path = self.state / 'release.env'
        path.write_text(path.read_text().replace(self.source['commit'], 'f' * 40))
        with self.assertRaisesRegex(ValueError, 'reviewed compatibility'): self.inspect()

    def test_legacy_manifest_without_contract_requires_the_exact_reviewed_source(self):
        legacy = metadata(); del legacy['upgradeCompatibility']
        path = self.state / 'release.json'; path.write_text(json.dumps(legacy)); path.chmod(0o600)
        self.assertEqual(self.inspect()['sourceProvenance'], 'reviewed-legacy-source')
        legacy['commit'] = 'f' * 40; path.write_text(json.dumps(legacy))
        with self.assertRaisesRegex(ValueError, 'legacy installed metadata differs'): self.inspect()

    def test_source_image_drift_and_conflicting_target_metadata_are_refused(self):
        path = self.state / 'release.env'; path.write_text(path.read_text().replace(IMAGE, IMAGE[:-1] + '0'))
        with self.assertRaisesRegex(ValueError, 'platform image differs'): self.inspect()
        path.write_text(env_text(self.source))
        self.target['commit'] = 'f' * 40
        (self.bundle / 'release.json').write_text(json.dumps(self.target))
        with self.assertRaisesRegex(ValueError, 'differs from release.env'): self.inspect()

    def test_new_maintenance_activity_during_inventory_invalidates_the_observation(self):
        original = self.host.inventory
        def concurrent_inventory():
            import maintenance as m
            j = m.Journal(self.work); j.begin('backup', {}); j.close()
            return original()
        self.host.inventory = concurrent_inventory
        with self.assertRaisesRegex(ValueError, 'changed during assessment'): self.inspect()

    def test_unsafe_metadata_and_journal_are_refused(self):
        path = self.state / 'release.json'; path.write_text(json.dumps(self.source))
        path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'unsafe installed'): self.inspect()
        path.unlink(); path.symlink_to(self.bundle / 'release.json')
        with self.assertRaisesRegex(ValueError, 'unsafe installed'): self.inspect()
        path.unlink(); self.work.mkdir(mode=0o700)
        journal = self.work / 'journal.json'; journal.write_text('private-invalid-journal'); journal.chmod(0o600)
        with self.assertRaises(ValueError): self.inspect()

    def test_unfinished_maintenance_and_orphan_write_fence_are_refused(self):
        self.work.mkdir(mode=0o700)
        import maintenance as m
        j = m.Journal(self.work); j.begin('backup', {}); j.close()
        with self.assertRaisesRegex(ValueError, 'interrupted maintenance'): self.inspect()
        j = m.Journal(self.work); j.save(phase='complete'); j.close()
        self.assertEqual(self.inspect()['assessment'], 'compatible-inputs')
        fence = Path(self.plan['database']).parent / '.maintenance'; fence.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'write fence'): self.inspect()

    def test_wrong_target_architecture_version_and_runtime_drift_are_refused(self):
        for version, arch in (('0.2.3', 'arm64'), ('0.2.2', 'amd64')):
            with self.assertRaisesRegex(ValueError, 'target does not match'):
                u.inspect_host(self.bundle, version, arch, BASELINES, self.host, self.state, self.work)
        self.deployment['spec']['template']['spec']['containers'][0]['image'] = 'different'
        with self.assertRaisesRegex(ValueError, 'live broker'): self.inspect()
        self.deployment['spec']['template']['spec']['containers'][0]['image'] = IMAGE
        self.ready['cluster'] = 'unavailable'
        with self.assertRaisesRegex(ValueError, 'not ready'): self.inspect()

    def test_cli_returns_a_blocked_report_without_disclosing_raw_sql_errors(self):
        import maintenance as m
        import sqlite3
        from unittest.mock import patch
        baselines = self.root / 'baselines.json'; baselines.write_text(json.dumps(BASELINES))
        argv = ['upgrade.py', '--bundle', str(self.bundle), '--version', '0.2.2',
                '--arch', 'arm64', '--baselines', str(baselines)]
        with patch.object(sys, 'argv', argv), patch.object(os, 'geteuid', return_value=0), \
                patch.object(m, 'Host', return_value=self.host), patch.object(m, 'STATE', self.state), \
                patch.object(m, 'WORK', self.work), \
                patch.object(u, 'inspect_host', side_effect=sqlite3.DatabaseError('private-query-and-value')), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(u.main(), 2)
        self.assertNotIn('private-query-and-value', output.getvalue())
        self.assertFalse(json.loads(output.getvalue())['upgradeAvailable'])


class InstallerAssessmentTests(unittest.TestCase):
    def test_assessment_conflicting_or_missing_options_are_rejected_before_host_checks(self):
        for extra in ([], ['--check'], ['--prepare-host'], ['--profile', 'home-https'], ['--renew-setup']):
            args = ['bash', str(ROOT / 'installer/install.sh'), '--version', '0.2.2', '--check-upgrade']
            if extra: args += ['--bundle', 'unused', '--checksum', 'unused']
            result = subprocess.run(args + extra, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('--check-upgrade requires', result.stderr)

    def test_published_installer_embeds_checker_and_reviewed_baselines(self):
        spec = importlib.util.spec_from_file_location('release_manifest_upgrade', ROOT / 'release/manifest.py')
        manifest = importlib.util.module_from_spec(spec); spec.loader.exec_module(manifest)
        import io, tarfile
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / 'install.sh').write_text((ROOT / 'installer/install.sh').read_text())
            (folder / 'INSTALL.md').write_text('Guide')
            for arch in ('amd64', 'arm64'):
                raw = json.dumps(dict(self_test=True, version='0.2.2', architecture=arch)).encode()
                with tarfile.open(folder / ('platform-v0.2.2-linux-' + arch + '.tar.gz'), 'w:gz') as archive:
                    item = tarfile.TarInfo('release.json'); item.size = len(raw); archive.addfile(item, io.BytesIO(raw))
            manifest.assemble(folder, '0.2.2', 'c' * 40)
            script = folder / 'install.sh'
            subprocess.run(['bash', '-n', str(script)], check=True)
            result = subprocess.run(['bash', '-c', 'source "$1"; upgrade_source', 'fixture', str(script)],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, (ROOT / 'installer/upgrade.py').read_text())
            result = subprocess.run(['bash', '-c', 'source "$1"; monitoring_source', 'fixture', str(script)],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout, (ROOT / 'installer/monitoring.py').read_text())
            for helper in ('monitoring_profile', 'monitoring_setup'):
                generated = subprocess.run(['bash', '-c', 'source "$1"; ' + helper + '_source', 'fixture', str(script)],
                                           capture_output=True, text=True, check=True)
                self.assertEqual(generated.stdout, (ROOT / ('installer/' + helper + '.py')).read_text())
            result = subprocess.run(['bash', '-c', 'source "$1"; upgrade_baselines_source', 'fixture', str(script)],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout), BASELINES)


if __name__ == '__main__':
    unittest.main()
