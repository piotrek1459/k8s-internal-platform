"""Evidence completeness and fixture ownership, without a cluster or credentials."""
import importlib.util
import io
import json
import gzip
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

ROOT = Path(__file__).resolve().parents[2]
EVALUATION = ROOT / 'tests/evaluation'
# Isolated module names avoid the e2e runner's unrelated common/host modules.
def module(name):
    spec = importlib.util.spec_from_file_location('evaluation_' + name, EVALUATION / (name + '.py'))
    value = importlib.util.module_from_spec(spec)
    saved = {key: sys.modules.get(key) for key in ('common', 'load', 'host', 'observability')}
    for key in saved:
        if key in globals():
            sys.modules[key] = globals()[key]
    try:
        spec.loader.exec_module(value)
    finally:
        for key, previous in saved.items():
            if previous is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = previous
    return value

common = module('common')
load = module('load')
analyzer = module('analyze')
host = module('host')
observability = module('observability')
comparison = module('compare_monitoring')


class EvaluationTests(unittest.TestCase):
    def test_missing_or_duplicate_scenarios_cannot_pass(self):
        plan = common.load_plan(EVALUATION / 'plan.json')
        self.assertFalse(common.lifecycle_acceptance([], plan)['passed'])
        rows = [{'method': method, 'repetition': i, 'stage': stage, 'seconds': seconds}
                for method in ('api', 'helm') for i in range(1, 4)
                for stage, seconds in (('deploy-v1', 10), ('update-v2', 5), ('unhealthy-v3-and-restoration', 310))]
        self.assertTrue(common.lifecycle_acceptance(rows, plan)['passed'])
        rows[0]['seconds'] = 31
        self.assertFalse(common.lifecycle_acceptance(rows, plan)['passed'])
        rows[0]['seconds'] = float('nan')
        self.assertFalse(common.lifecycle_acceptance(rows, plan)['passed'])
        rows[0]['seconds'] = 10
        rows.append(dict(rows[0]))
        self.assertFalse(common.lifecycle_acceptance(rows, plan)['passed'])

    def test_load_requires_complete_count_and_keeps_errors(self):
        row = {'sequence': 0, 'warmup': False, 'success': True, 'latencyMilliseconds': 5}
        self.assertFalse(load.summarize([row])['targetsPassed'])
        self.assertFalse(load.summarize([row], expected_count=2)['targetsPassed'])
        self.assertTrue(load.summarize([row], expected_count=1)['targetsPassed'])
        duplicate = [row, row]
        self.assertFalse(load.summarize(duplicate, expected_count=2)['targetsPassed'])
        failed = {**row, 'sequence': 1, 'success': False, 'error': 'TimeoutError'}
        result = load.summarize([row, failed], expected_count=2)
        self.assertEqual(result['successRate'], .5)
        self.assertFalse(result['targetsPassed'])
        late = {**row, 'scheduleDelaySeconds': 3}
        self.assertFalse(load.summarize([late], expected_count=1)['targetsPassed'])

    def test_foreign_recreated_release_refuses_cleanup(self):
        run = 'a' * 12
        name = 'eval-' + run + '-helm-1'
        live = {'metadata': {'uid': 'original', 'labels': {'name': name, 'owner': 'helm'}}}
        common.require_owned_release(run, name, 'original', live)
        for uid, release, identity in [('recreated', name, run), ('original', 'platform', run), ('original', name, 'bad')]:
            with self.assertRaises(ValueError):
                common.require_owned_release(identity, release, uid, live)

    def test_reference_headroom_rounds_up_and_rejects_no_evidence(self):
        self.assertEqual(common.derive_reference_preset(6, 7 * 2**20),
                         {'cpuRequest': '25m', 'cpuLimit': '250m', 'memoryRequest': '32Mi', 'memoryLimit': '128Mi'})
        self.assertEqual(common.derive_reference_preset(26, 20 * 2**20),
                         {'cpuRequest': '75m', 'cpuLimit': '250m', 'memoryRequest': '48Mi', 'memoryLimit': '128Mi'})
        with self.assertRaises(ValueError):
            common.derive_reference_preset(0, 1)

    def test_invalid_numbers_are_not_statistics(self):
        for value in (float('nan'), float('inf'), -1, True):
            with self.assertRaises(ValueError):
                common.describe([value])
        self.assertEqual(common.percentile([3, 1, 2], 95), 3)
        self.assertIsNone(common.describe([])['median'])

    def test_evidence_files_are_private(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'result.json'
            common.write_json(path, {'human': None})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIsNone(json.loads(path.read_text())['human'])

    def test_missing_reference_is_not_a_cold_layer_pull(self):
        descriptors = [{'digest': 'manifest', 'size': 10, 'kind': 'manifest'},
                       {'digest': 'layer', 'size': 50, 'kind': 'layer'}]
        result = common.content_state(descriptors, {'layer'})
        self.assertEqual(result['condition'], 'partial-cache')
        self.assertEqual(result['missingLayerBytes'], 0)
        self.assertEqual(common.content_state(descriptors, set())['condition'], 'compressed-content-absent')
        self.assertFalse(common.content_state(descriptors, set())['fullyColdPullProven'])
        self.assertFalse(common.content_state(descriptors, set(), ['chain'], {'chain'})['fullyColdPullProven'])
        self.assertTrue(common.content_state(descriptors, set(), ['chain'], set())['fullyColdPullProven'])
        self.assertEqual(common.content_state(descriptors, {'manifest', 'layer'})['condition'], 'all-content-cached')
        with self.assertRaises(ValueError):
            common.content_state([], set())

    def test_active_or_renamed_application_refuses_cleanup(self):
        run = 'a' * 12
        recorded = {'name': 'eval-' + run + '-load'}
        live = {'id': 'app_test', 'name': recorded['name'], 'activeOperationId': ''}
        common.require_application(run, 'app_test', recorded, live)
        for changes in ({'id': 'app_other'}, {'name': 'production'}, {'activeOperationId': 'op_active'}):
            with self.assertRaises(ValueError):
                common.require_application(run, 'app_test', recorded, {**live, **changes})

    def test_resource_analysis_refuses_partial_data_and_reports_oom(self):
        plan = common.load_plan(EVALUATION / 'plan.json')
        plan.update(idleSeconds=2, loadedSeconds=2, warmupSeconds=1, requestRatePerSecond=2)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); host = root/'host'; client = root/'client'
            host.mkdir(); client.mkdir()
            fixture = {'appID': 'app_fixture', 'image': 'demo@sha256:pinned', 'access': {'url': 'https://fixture.test/'}}
            identity = {'containerID': 'original', 'restartCount': 0}
            common.write_json(host/'identity-before.json', {'appID': fixture['appID'], 'containers': [identity]})
            common.write_json(host/'summary.json', {'appID': fixture['appID'], 'evidenceValid': True, 'sampleCount': 7, 'containersAfter': [identity]})
            common.write_json(client/'summary.json', {'url': 'https://fixture.test/version', 'ratePerSecond': 2, 'durationSeconds': 2, 'warmupSeconds': 1, 'maximumOutstandingRequests': 32})
            observations = [{'sequence': i, 'warmup': i < 2, 'scheduledEpochSeconds': 1+i/2, 'success': True, 'latencyMilliseconds': 10} for i in range(6)]
            (client/'requests.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in observations))
            samples = [{'epochSeconds': i, 'hostCPU': f'cpu {i*10} 0 0 {i*90} 0 0 0 0 0 0', 'hostMemoryBytes': {'MemTotal': 8*2**30, 'MemAvailable': 6*2**30, 'SwapTotal': 4*2**30, 'SwapFree': 4*2**30}, 'temperatureCelsius': 50, 'freeDiskBytes': 10*2**30, 'containers': [
                {'containerID': 'original', 'memoryPeakBytes': 10*2**20, 'memoryCurrentBytes': 8*2**20,
                 'memoryEvents': {'oom_kill': 0}, 'CPU': {'usage_usec': i*1000, 'throttled_usec': 0, 'nr_periods': i*10, 'nr_throttled': 0}}]} for i in range(7)]
            def save():
                (host/'samples.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in samples))
            save()
            self.assertTrue(analyzer.analyze(host, client, fixture, plan)['targetsPassed'])
            samples[-1]['containers'][0]['memoryEvents']['oom_kill'] = 1
            save()
            result = analyzer.analyze(host, client, fixture, plan)
            self.assertFalse(result['targetsPassed'])
            self.assertFalse(result['targetChecks']['OOMKills'])
            raw = (host/'samples.jsonl').read_bytes()
            (host/'samples.jsonl.gz').write_bytes(gzip.compress(raw))
            (host/'samples.jsonl').unlink()
            self.assertFalse(analyzer.analyze(host, client, fixture, plan)['targetsPassed'])
            samples.pop();save()
            with self.assertRaises(ValueError):
                analyzer.analyze(host, client, fixture, plan)

    def test_private_load_fingerprints_hosts_and_omits_unexpected_content(self):
        for version in ('v1', 'sensitive-response'):
            connection = MagicMock()
            response = connection.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({'version': version, 'hostname': 'sensitive-pod'}).encode()
            with tempfile.TemporaryDirectory() as directory, patch.object(load.ssl, 'create_default_context'), \
                    patch.object(load.http.client, 'HTTPSConnection', return_value=connection):
                folder = Path(directory)
                result = load.run('https://sensitive.test/version', folder, 'test-ca', address='192.0.2.1',
                                  rate=1, seconds=1, warmup=0, expected_version='v1', redact_target=True)
                self.assertEqual(result['successful'], int(version == 'v1'))
                self.assertTrue(comparison.fingerprint(result['targetFingerprint']))
                request = json.loads((folder / 'requests.jsonl').read_text())
                self.assertTrue(comparison.fingerprint(request['applicationFingerprint']))
                for path in folder.iterdir():
                    self.assertNotIn('sensitive', path.read_text())
                    self.assertNotIn('192.0.2.1', path.read_text())

    def test_interrupted_load_retains_partial_requests_and_refuses_overwrite(self):
        connection = MagicMock()
        response = connection.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"version":"v1"}'
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)/'attempt'
            with patch.object(load.ssl, 'create_default_context'), patch.object(load.http.client, 'HTTPSConnection', return_value=connection), patch.object(load.time, 'sleep', side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    load.run('https://fixture.test/', folder, 'test-ca', rate=20, seconds=1, warmup=0, expected_version='v1')
                retained = (folder/'requests.jsonl').read_text().splitlines()
                self.assertGreaterEqual(len(retained), 1)
                self.assertFalse((folder/'summary.json').exists())
                original = (folder/'requests.jsonl').read_bytes()
                with self.assertRaises(FileExistsError):
                    load.run('https://fixture.test/', folder, 'test-ca', rate=20, seconds=1, warmup=0, expected_version='v1')
                self.assertEqual((folder/'requests.jsonl').read_bytes(), original)


class ObservabilityTests(unittest.TestCase):
    def test_inventory_excludes_workload_names_and_rejects_restarts(self):
        pod = {'metadata': {'uid': 'private-id', 'namespace': 'platform-apps'},
               'status': {'phase': 'Running', 'conditions': [{'type': 'Ready', 'status': 'True'}],
                          'containerStatuses': [{'ready': True, 'containerID': 'private-container',
                                                 'imageID': 'private-image', 'restartCount': 0}]},
               'spec': {'containers': [{'name': 'private-app'}]}}
        cluster = MagicMock()
        cluster.kube.return_value = {'items': [pod]}
        release = {'version': '1.0.0', 'commit': 'a' * 40, 'architecture': 'arm64',
                   'helm': 'v3.22.0', 'k3s': 'v1.36.5+k3s1', 'unrelated': 'private-field'}
        with patch.object(observability.platform, 'machine', return_value='aarch64'), \
                patch.object(observability, 'RELEASE') as path:
            path.read_text.return_value = json.dumps(release)
            before = observability.identity(cluster)
            self.assertNotIn('private-', json.dumps(before))
            self.assertEqual(before['applicationPods'], 1)
            pod['status']['containerStatuses'][0]['restartCount'] += 1
            self.assertNotEqual(before, observability.identity(cluster))
            pod['status']['phase'] = 'Pending'
            with self.assertRaises(ValueError):
                observability.identity(cluster)
            release['architecture'] = 'amd64'
            path.read_text.return_value = json.dumps(release)
            with self.assertRaisesRegex(ValueError, 'architecture'):
                observability.identity(cluster)

    def test_profiles_require_both_maintenance_and_matching_ready_products(self):
        def pod(namespace, name):
            return {'metadata': {'uid': name, 'namespace': namespace, 'labels': {'app': name}},
                    'spec': {'containers': [{'resources': {}}]},
                    'status': {'phase': 'Running', 'conditions': [{'type': 'Ready', 'status': 'True'}],
                               'containerStatuses': [{'ready': True, 'containerID': name,
                                                      'imageID': 'secret-image', 'restartCount': 0}]}}
        cluster = MagicMock()
        pods = [pod('platform-apps', 'demo')]
        cluster.kube.return_value = {'items': pods}
        enabled = {'state': 'enabled', 'ready': sorted(observability.PRODUCTS), 'healthy': True}
        with patch.object(observability.platform, 'machine', return_value='aarch64'), \
                patch.object(observability, 'RELEASE') as path:
            path.read_text.return_value = json.dumps({'version': '1.0.0', 'commit': 'a' * 40, 'architecture': 'arm64',
                                                      'helm': 'v3.22.0', 'k3s': 'v1.36.5+k3s1'})
            cluster.command.return_value = '{"state":"disabled"}'
            base = observability.identity(cluster, 'lightweight')
            with self.assertRaises(ValueError):
                observability.identity(cluster, 'full')
            pods.extend(pod('observability', name) for name in sorted(observability.PRODUCTS))
            with self.assertRaises(ValueError):
                observability.identity(cluster, 'lightweight')
            for invalid in [dict(enabled, healthy=False), dict(enabled, ready=['loki']), {'state': 'removing'}]:
                cluster.command.return_value = json.dumps(invalid)
                with self.assertRaises(ValueError):
                    observability.identity(cluster, 'full')
            cluster.command.return_value = json.dumps(enabled)
            full = observability.identity(cluster, 'full')
            self.assertEqual(full['baseInstanceFingerprint'], base['baseInstanceFingerprint'])
            self.assertNotIn('secret-image', json.dumps(full))
            self.assertEqual(full['monitoringPods'], 4)
            pods[-1] = pods[-2]
            with self.assertRaises(ValueError):
                observability.identity(cluster, 'full')

    def test_cpu_ignores_guest_duplicates_and_excludes_iowait_from_busy_time(self):
        with patch.object(Path, 'read_text', return_value='cpu  10 0 5 70 15 0 0 0 4 3\n'), \
                patch.object(observability, 'memory_info', return_value={'MemTotal': 100, 'MemAvailable': 90}), \
                patch.object(observability.shutil, 'disk_usage'):
            current = observability.read_sample()['cpuTicks']
        self.assertEqual(observability.busy_percent([0] * 8, current), 15)
        for previous in (current, [0, 0, 0, 0, 16, 0, 0, 0], [0] * 7):
            with self.assertRaises(ValueError):
                observability.busy_percent(previous, current)

    def run_window(self, rows, after=1, elapsed=(0, 1, 2, 3), wall=(100, 101, 102, 103)):
        stream = io.StringIO()
        with patch.object(observability, 'identity', side_effect=[{'test': 1}, {'test': after}]), \
                patch.object(observability.time, 'monotonic', side_effect=[0, *[x for t in elapsed for x in (t, t)]]), \
                patch.object(observability.time, 'time', side_effect=wall), \
                patch.object(observability.time, 'sleep'), patch.object(observability, 'read_sample', side_effect=rows):
            success = observability.sample(None, stream, 'idle', 3)
        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual(records[-1]['complete'], success)
        return records

    def rows(self):
        return [{'cpuTicks': [t, 0, 0, 3 * t, 0, 0, 0, 0], 'memoryTotalBytes': 100, 'memoryAvailableBytes': 70 + t,
                 'diskTotalBytes': 200, 'diskFreeBytes': 150 - t, 'diskUsedBytes': 50 + t} for t in range(4)]

    def test_summary_requires_all_stable_intervals(self):
        summary = self.run_window(self.rows())[-1]
        self.assertEqual(summary, {'kind': 'summary', 'complete': True, 'samples': 4, 'cpuBusyPercent': 25,
                                   'medianUsedMemoryBytes': 28.5, 'minimumFreeDiskBytes': 147,
                                   'diskUsedChangeBytes': 3})
        broken = self.rows()
        broken[2]['cpuTicks'][0] = 0
        for records in [self.run_window(broken), self.run_window(self.rows(), after=2),
                        self.run_window(self.rows(), elapsed=(0, 1, 2.8, 3), wall=(100, 101, 102.8, 103)),
                        self.run_window(self.rows(), wall=(100, 101, 1102, 1103)),
                        self.run_window([self.rows()[0], OSError('private-file')])]:
            self.assertFalse(records[-1]['complete'])
            self.assertGreater(records[-1]['samples'], 0)
            self.assertNotIn('cpuBusyPercent', records[-1])
            self.assertNotIn('private-file', json.dumps(records))

    def test_private_output_is_exclusive_even_after_interruption(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'idle.jsonl'
            with patch.object(sys, 'argv', ['observability.py', '--condition', 'idle', '--output', str(path)]), \
                    patch.object(observability.platform, 'system', return_value='Linux'), \
                    patch.object(observability, 'identity', side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    observability.main()
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                original = path.read_bytes()
                self.assertEqual(json.loads(original)['kind'], 'attempt')
                with self.assertRaises(FileExistsError):
                    observability.main()
                self.assertEqual(path.read_bytes(), original)


class MonitoringComparisonTests(unittest.TestCase):
    evidence = ROOT / 'tests/experiments/2026-12-18-v0.2.11-native'
    paired = evidence / 'paired'
    full = paired / 'pair-1/full'

    def test_published_comparison_recomputes_from_six_trials(self):
        actual = comparison.compare(self.paired)
        self.assertEqual(actual, json.loads((self.evidence / 'paired-summary.json').read_text()))
        self.assertEqual([p['first'] for p in actual['pairs']], ['full', 'lightweight', 'full'])
        self.assertEqual(actual['shared']['applicationPods'], 3)
        for pair in actual['pairs']:
            for row in pair['observations'].values():
                self.assertEqual(row['loaded']['requests'], 1200)
                self.assertGreaterEqual(row['steadySamples'], 59)

    def test_rejects_missing_records_changed_server_and_invalid_schedule(self):
        folder = self.full / 'client'
        rows = comparison.rows(folder / 'requests.jsonl')
        for change in ({'applicationFingerprint': 'a' * 64}, {'sequence': -1},
                       {'scheduledEpochSeconds': 1}, {'error': 'client_saturated'},
                       {'applicationHostname': 'private-host'}, {'latencyMilliseconds': 100000},
                       {'latencyMilliseconds': float('nan')}):
            index = next(i for i, r in enumerate(rows) if r['success'])
            copy = rows.copy()
            copy[index] = dict(copy[index], **change)
            with self.subTest(change=change), patch.object(comparison, 'rows', return_value=copy):
                with self.assertRaises(ValueError):
                    comparison.client(folder)
        with patch.object(comparison, 'rows', return_value=rows[1:]), self.assertRaises(ValueError):
            comparison.client(folder)

    def test_rejects_changed_counter_summary_profile_and_clock(self):
        for index, change in [(0, {'declaredProfile': 'lightweight'}), (1, {'runningContainers': 1}),
                              (4, {'diskTotalBytes': 0}), (5, {'epochSeconds': 1}),
                              (-1, {'cpuBusyPercent': -1})]:
            rows = comparison.rows(self.full / 'idle.jsonl')
            rows[index].update(change)
            with self.subTest(change=change), patch.object(comparison, 'rows', return_value=rows):
                with self.assertRaises(ValueError):
                    comparison.window(self.full, 'full', 'idle')
        clock = json.loads((self.full / 'clock.json').read_text())
        clock['hostEpochSeconds'] -= 2
        with patch.object(Path, 'read_text', return_value=json.dumps(clock)), self.assertRaisesRegex(ValueError, 'clock'):
            comparison.trial(self.full, 'full')

    def test_pairing_rejects_changes_overlap_and_repeated_order(self):
        baseline = json.loads((self.evidence / 'paired-summary.json').read_text())

        def replay(field):
            for pair in baseline['pairs']:
                for name in comparison.PROFILES:
                    shared = baseline['shared'].copy()
                    observation = pair['observations'][name].copy()
                    if pair['pair'] == 2 and name == 'full':
                        if field in ('baseInstanceFingerprint', 'target'):
                            shared[field] = 'changed'
                        elif field == 'monitoringFingerprint':
                            observation[field] = 'b' * 64
                        elif field == 'overlap':
                            observation['start'] = pair['observations']['lightweight']['start']
                        else:
                            observation['end'] = pair['observations']['lightweight']['start'] - 1
                            observation['start'] = observation['end'] - 1
                    yield shared, observation

        for field in ('baseInstanceFingerprint', 'target', 'monitoringFingerprint', 'overlap', 'order'):
            with self.subTest(field=field), patch.object(comparison, 'trial', side_effect=replay(field)):
                with self.assertRaises(ValueError):
                    comparison.compare(self.paired)
