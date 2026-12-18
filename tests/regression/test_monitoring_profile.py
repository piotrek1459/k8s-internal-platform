"""Creation and cleanup authority for the private monitoring stack."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'installer'))
import maintenance as m
import monitoring
import monitoring_profile as spec
import monitoring_setup as setup


class ProfileTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        state = patch.object(m, 'STATE', root)
        state.start()
        self.addCleanup(state.stop)
        self.installation = '123456abcdef'
        self.token, self.password = 'kip_ob_'+'f'*64, 'password-canary'
        self.resources = {(r['kind'], r['metadata']['name']): r
                          for r in spec.resources(self.installation, self.token, self.password)}
        self.host = Mock()
        self.host.identity.return_value = {'installationID': self.installation}
        self.host.kube.return_value = None
        self.control = setup.Profile(self.host)

    def test_pinned_restricted_writers_match_maintenance_contract(self):
        self.assertEqual(len(self.resources), 22)
        for (kind, name), obj in self.resources.items():
            self.assertEqual(obj['metadata']['labels'][monitoring.LABEL], self.installation)
            if kind == 'Namespace':
                self.assertEqual(name, 'observability')
                continue
            self.assertEqual(obj['metadata']['namespace'], 'observability')
            if kind == 'Deployment':
                pod = obj['spec']['template']['spec']
                monitoring.check_pod(pod, name)
                self.assertFalse(pod['automountServiceAccountToken'])
                self.assertTrue(pod['securityContext']['runAsNonRoot'])
                c = pod['containers'][0]
                self.assertFalse(c['securityContext']['allowPrivilegeEscalation'])
                self.assertTrue(c['securityContext']['readOnlyRootFilesystem'])
                self.assertTrue({'cpu', 'memory', 'ephemeral-storage'} <= c['resources']['limits'].keys())
                self.assertIn(('NetworkPolicy', name), self.resources)
            elif kind == 'Service':
                self.assertEqual(obj['spec']['type'], 'ClusterIP')
                self.assertNotEqual(name, 'grafana')
            elif kind == 'PersistentVolumeClaim':
                self.assertEqual(obj['spec']['resources']['requests']['storage'], '1Gi')
            else:
                self.assertIn(kind, monitoring.SUPPORT)
        self.assertEqual(spec.GRAFANA['SERVER_HTTP_ADDR'], '127.0.0.1')
        self.assertEqual(spec.GRAFANA['AUTH_ANONYMOUS_ENABLED'], 'false')
        self.assertEqual(spec.policy('grafana')['ingress'], [])
        self.assertEqual(spec.policy('loki')['egress'], [])

    def test_dashboard_distinguishes_replica_counts_and_labels_each_series(self):
        dashboard = json.loads(self.resources['ConfigMap', 'grafana']['data']['platform.json'])
        panels = {p['title']: p for p in dashboard['panels']}
        self.assertEqual(len(panels), 12)
        replicas = panels['Ready and desired replicas']['targets']
        self.assertEqual([(t['expr'], t['legendFormat']) for t in replicas],
                         [('kip_application_ready_replicas', 'Ready'),
                          ('kip_application_desired_replicas', 'Desired')])
        for p in panels.values():
            if p['type'] == 'timeseries':
                targets = p['targets']
                self.assertEqual(len(targets), len({t['refId'] for t in targets}))
                self.assertTrue(all(t['legendFormat'] for t in targets))
        for title in ('Scrape health', 'Host CPU busy', 'Host memory used'):
            defaults = panels[title]['fieldConfig']['defaults']
            self.assertEqual((defaults['min'], defaults['max']), (0, 1))

    def test_secrets_and_rbac_are_isolated(self):
        for (kind, name), resource in self.resources.items():
            data = json.dumps(resource)
            for owner, value in [('prometheus', self.token), ('grafana', self.password)]:
                self.assertNotIn(value, data)
                self.assertEqual(base64.b64encode(value.encode()).decode() in data, (kind, name) == ('Secret', owner))
            if kind in ('ConfigMap', 'Secret'):
                self.assertTrue(resource['immutable'])
        self.assertEqual(self.resources['ConfigMap', 'prometheus']['data']['scrape.sha256'],
                         hashlib.sha256(self.token.encode()).hexdigest())
        self.assertEqual(self.resources['Role', 'prometheus']['rules'], [
            {'apiGroups': [''], 'resources': ['configmaps'], 'resourceNames': ['prometheus'], 'verbs': ['get']}])
        self.assertEqual(self.resources['RoleBinding', 'prometheus']['subjects'],
                         [{'kind': 'ServiceAccount', 'name': 'platform-broker', 'namespace': 'platform-system'}])

    def test_foreign_namespace_refused_without_adoption(self):
        self.host.kube.return_value = self.resources['Namespace', 'observability']
        with patch.object(self.control, 'submit') as submit:
            for fn in (self.control.status, self.control.enable, self.control.credentials,
                       lambda: self.control.disable(self.installation)):
                with self.assertRaises(m.MaintenanceError):
                    fn()
            submit.assert_not_called()
        self.assertFalse(self.control.pending.exists() or self.control.receipt.exists())

    def test_pending_intent_blocks_backup_and_wrong_confirmation(self):
        self.control.save({'installationID': self.installation, 'phase': 'creating', 'namespaceUID': None})
        with self.assertRaisesRegex(m.MaintenanceError, 'incomplete monitoring'):
            m.Host().inventory()
        with self.assertRaises(m.MaintenanceError):
            self.control.disable('other')
        self.assertTrue(self.control.pending.exists())
        self.assertEqual(self.control.disable(self.installation)['state'], 'disabled')

    def test_unrecorded_create_response_cannot_authorize_deletion(self):
        self.control.save({'installationID': self.installation, 'phase': 'creating', 'namespaceUID': None})
        self.host.kube.return_value = {'metadata': {'uid': 'unknown', 'labels': {monitoring.LABEL: self.installation}}}
        with patch.object(self.control, 'submit') as submit, self.assertRaises(m.MaintenanceError):
            self.control.disable(self.installation)
        submit.assert_not_called()
        self.assertTrue(self.control.pending.exists())

    def test_pending_intent_rejects_replaced_or_unsafe_files(self):
        self.control.save({'installationID': 'foreign', 'phase': 'creating'})
        with self.assertRaises(m.MaintenanceError):
            self.control.status()
        self.control.pending.chmod(0o644)
        with self.assertRaisesRegex(m.MaintenanceError, 'unsafe'):
            self.control.read_pending()
        self.control.pending.unlink()
        self.control.pending.symlink_to('missing')
        with self.assertRaisesRegex(m.MaintenanceError, 'unsafe'):
            self.control.read_pending()

    def test_capacity_fails_before_first_write(self):
        with patch.object(setup, 'capacity', side_effect=m.MaintenanceError('capacity')), \
                patch.object(self.control, 'submit') as submit, self.assertRaisesRegex(m.MaintenanceError, 'capacity'):
            self.control.enable()
        submit.assert_not_called()
        self.assertFalse(self.control.pending.exists())

    def test_setup_respects_incomplete_journal(self):
        journal = Mock(data={'kind': 'backup', 'phase': 'quiescing'})
        with patch.object(m, 'Journal', return_value=journal), patch.object(m.os, 'geteuid', return_value=0), \
                patch.object(m.sys, 'platform', 'linux'), patch.object(m.os, 'umask'), \
                patch.object(m.sys, 'argv', ['platform-maintenance', 'monitoring', 'enable']), \
                patch.object(setup, 'Profile') as control, self.assertRaisesRegex(m.MaintenanceError, 'interrupted'):
            m.main()
        control.assert_not_called()
        journal.close.assert_called_once()
