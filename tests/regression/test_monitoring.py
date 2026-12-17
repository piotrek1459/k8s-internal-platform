"""Fail-closed inventory and recovery boundaries for the optional profile."""
import contextlib
import copy
import json
import os
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'installer'))
import maintenance as m
import monitoring as profile
import upgrade_host


def uid():
    return str(uuid.uuid4())


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.multiple(m, STATE=root / 'etc', STORAGE=root / 'storage', SERVER=root / 'server'))
        m.STATE.mkdir()
        (m.SERVER / 'db').mkdir(parents=True)
        (m.SERVER / 'db/state.db').touch()
        self.identity = {'installationID': '123456abcdef', 'nodeName': 'fixture', 'k3sVersion': 'v1',
                         'platformVersion': '0.2.9', 'platformCommit': 'f' * 40, 'architecture': 'arm64'}
        self.receipt = m.STATE / profile.RECEIPT
        labels = {profile.LABEL: self.identity['installationID']}
        ns = profile.NAMESPACE

        def metadata(name):
            return {'name': name, 'namespace': ns, 'uid': uid(), 'labels': dict(labels), 'resourceVersion': '12'}

        namespace = {'metadata': metadata(ns)}
        self.objects = {'nodes': [{'metadata': {'name': 'fixture'}, 'status': {'nodeInfo': {'kubeletVersion': 'v1'}}}],
                        'namespaces': [namespace], 'pvc': [], 'deployments': [], profile.KINDS: []}
        self.pvs = {}
        for name in (*profile.CLAIMS, 'platform-metadata'):
            meta = metadata(name)
            if name == 'platform-metadata':
                meta['namespace'] = 'platform-system'
            path = m.STORAGE / ('pvc-' + meta['uid'] + '_' + meta['namespace'] + '_' + name)
            path.mkdir(parents=True)
            spec = {'storageClassName': 'local-path', 'volumeName': name, 'volumeMode': 'Filesystem',
                    'accessModes': ['ReadWriteOnce'], 'resources': {'requests': {'storage': '1Gi'}}}
            self.objects['pvc'].append({'metadata': meta, 'spec': spec, 'status': {'phase': 'Bound'}})
            self.pvs[name] = {'metadata': {'uid': uid()}, 'spec': {'claimRef': copy.deepcopy(meta),
                              'storageClassName': 'local-path', 'capacity': {'storage': '1Gi'}, 'hostPath': {'path': str(path)}}}
        with contextlib.closing(sqlite3.connect(path / 'platform.db')) as db:
            db.executescript('CREATE TABLE applications(id, deleted); CREATE TABLE schema_migrations(name);'
                             'CREATE TABLE volumes(id,pvc_name,pvc_uid,creation_nonce,deleted);'
                             'CREATE TABLE revisions(chart_version,chart_artifact_digest,frozen);')
        for name in profile.WRITERS:
            pod = {'containers': [{'image': 'registry.invalid/demo@sha256:' + 'd' * 64}]}
            if name + '-data' in profile.CLAIMS:
                pod['volumes'] = [{'persistentVolumeClaim': {'claimName': name + '-data'}}]
            self.objects['deployments'].append({'kind': 'Deployment', 'metadata': metadata(name),
                                                'spec': {'replicas': 1, 'strategy': {'type': 'Recreate'}, 'template': {'spec': pod}}})
        self.record = {'schemaVersion': 1, 'installationID': self.identity['installationID'],
                       'namespaceUID': namespace['metadata']['uid'], 'resources': {},
                       'deployments': {d['metadata']['name']: profile.fingerprint(d) for d in self.objects['deployments']},
                       'volumes': {c['metadata']['name']: {'uid': c['metadata']['uid'],
                                   'pvUID': self.pvs[c['metadata']['name']]['metadata']['uid']}
                                   for c in self.objects['pvc'] if c['metadata']['namespace'] == ns}}
        self.objects['deployments'].append({'metadata': {'name': 'platform', 'namespace': 'platform-system',
                                                        'uid': uid()}, 'spec': {'replicas': 1}})
        m.atomic(self.receipt, json.dumps(self.record).encode())
        self.host = m.Host()
        self.host.identity = lambda: self.identity
        self.host.kube = self.kube
        proc = root / 'proc'
        proc.mkdir()
        stack.enter_context(patch.object(m, 'Path', side_effect=lambda *a: proc if a == ('/proc',) else Path(*a)))

    def kube(self, *args):
        if args[:2] == ('get', 'pv'):
            return self.pvs[args[2]]
        if args[:2] == ('get', 'namespace'):
            return self.objects['namespaces'][0] if self.objects['namespaces'] else None
        kind = args[3] if args[0] == '-n' else args[1]
        objects = self.objects.get(kind, [])
        if args[0] == '-n':
            objects = [o for o in objects if o['metadata']['namespace'] == args[1]]
        return {'items': objects}

    def test_inventory_and_snapshot_bind_the_exact_profile(self):
        plan = self.host.inventory()
        plan['capturedAt'] = 1
        self.assertEqual(len(m.validate_plan(plan, self.identity)), 3)
        self.assertEqual(plan['monitoring'], self.record)
        self.assertNotIn('registry.invalid', json.dumps(plan))
        for mutate in (lambda p: p.pop('monitoring'), lambda p: p['deployments'].pop(0),
                       lambda p: p['volumes'].pop(0), lambda p: p['volumes'][0].update(pvUID=uid()),
                       lambda p: p['volumes'][0].update(path=p['volumes'][0]['path'] + '-foreign'),
                       lambda p: p['monitoring'].update(installationID='foreign'),
                       lambda p: p['monitoring'].update(schemaVersion=True),
                       lambda p: p['deployments'][0].update(replicas=0),
                       lambda p: p['monitoring']['deployments']['grafana'].update(uid=p['monitoring']['namespaceUID'])):
            other = copy.deepcopy(plan)
            mutate(other)
            with self.assertRaises(ValueError):
                m.validate_plan(other, self.identity)

    def test_receipt_must_be_private_regular_single_link_and_present_on_both_sides(self):
        self.receipt.chmod(0o644)
        with self.assertRaises(profile.InvalidProfile):
            self.host.inventory()
        self.receipt.chmod(0o600)
        alias = self.receipt.with_name('alias')
        os.link(self.receipt, alias)
        with self.assertRaises(profile.InvalidProfile):
            self.host.inventory()
        self.receipt.unlink()
        self.receipt.symlink_to(alias)
        with self.assertRaises(profile.InvalidProfile):
            self.host.inventory()
        self.receipt.unlink()
        with self.assertRaises(profile.InvalidProfile):
            self.host.inventory()
        alias.rename(self.receipt)
        self.objects['namespaces'].clear()
        with self.assertRaises(profile.InvalidProfile):
            self.host.inventory()

    def test_live_resource_drift_is_refused_before_any_scale(self):
        original = self.objects
        for mutate in (lambda o: o['namespaces'][0]['metadata'].update(uid=uid()),
                       lambda o: o['deployments'][0]['metadata'].update(uid=uid()),
                       lambda o: o['deployments'][0]['spec'].update(replicas=2),
                       lambda o: o['deployments'][0]['spec']['template']['spec'].update(hostNetwork=True),
                       lambda o: o['deployments'][1]['metadata']['labels'].clear(),
                       lambda o: o['pvc'][0].update(status={'phase': 'Pending'}),
                       lambda o: o['pvc'][0]['spec']['resources']['requests'].update(storage='2Gi'),
                       lambda o: o['pvc'][0]['metadata'].update(uid=uid()),
                       lambda o: o['pvc'].pop(0), lambda o: o['deployments'].pop(0),
                       lambda o: o['deployments'].append(copy.deepcopy(o['deployments'][0]))):
            self.objects = copy.deepcopy(original)
            mutate(self.objects)
            with self.assertRaises(profile.InvalidProfile):
                self.host.inventory()
        self.objects = original
        pv = self.pvs['loki-data']
        for field in (pv['metadata'], pv['spec']['claimRef']):
            with patch.dict(field, uid=uid()), self.assertRaises(profile.InvalidProfile):
                self.host.inventory()
        with patch.dict(pv['spec']['hostPath'], path=str(m.STORAGE)), self.assertRaises(profile.InvalidProfile):
            self.host.inventory()

    def test_unowned_children_and_external_routes_are_rejected(self):
        for kind in ('Job', 'Ingress', 'HorizontalPodAutoscaler', 'Pod', 'ReplicaSet', 'Service', 'Secret'):
            obj = {'kind': kind, 'metadata': {'namespace': profile.NAMESPACE, 'name': 'loki', 'uid': uid(),
                   'labels': {profile.LABEL: self.identity['installationID']}}, 'spec': {'type': 'NodePort'}}
            self.objects[profile.KINDS] = [obj]
            with self.subTest(kind=kind), self.assertRaises(profile.InvalidProfile):
                self.host.inventory()

    def test_scale_rechecks_fingerprint_before_resource_version_guarded_patch(self):
        plan = self.host.inventory()
        d = plan['deployments'][0]
        obj = self.objects['deployments'][0]
        with patch.object(self.host, 'kube', return_value=obj) as kube:
            self.host.scale_writer(plan, d, 0)
            changes = json.loads(kube.call_args.args[-1])
            self.assertEqual([x['value'] for x in changes], [d['uid'], '12', 0])
            kube.reset_mock()
            obj['spec']['template']['spec']['containers'][0]['image'] = 'untrusted:latest'
            with self.assertRaises(profile.InvalidProfile):
                self.host.scale_writer(plan, d, 0)
            self.assertEqual(kube.call_count, 1)

    def test_holds_allow_interrupted_resumption_but_never_a_live_snapshot(self):
        plan = self.host.inventory()
        host = upgrade_host.UpgradeHost(None)
        host.kube = self.kube
        for writer in self.objects['deployments'][:4]:
            writer['spec']['replicas'] = 0
            host.verify_monitoring(plan, (0, 1))
            if writer != self.objects['deployments'][3]:
                with self.assertRaises(profile.InvalidProfile):
                    host.verify_monitoring(plan, (0,))
        host.verify_monitoring(plan, (0,))
        self.receipt.unlink()
        with self.assertRaises(m.MaintenanceError):
            host.verify_monitoring(plan, (0, 1))

    def test_actual_size_is_checked_before_backup_and_again_in_the_cold_archive(self):
        plan = self.host.inventory()
        paths = [Path(v['path']) for v in plan['volumes'][:2]]
        (paths[0] / 'segment').write_bytes(b'12345')
        archive = m.STATE.parent / 'volumes.tar'
        m.component(archive, paths)
        with patch.object(profile, 'LIMIT', 4):
            with self.assertRaises(profile.InvalidProfile):
                self.host.inventory()
            with tarfile.open(archive) as source, self.assertRaises(profile.InvalidProfile):
                profile.check_archive(source, 'volumes.tar', plan, m.STATE)
        m.component(archive, paths[:1])
        with tarfile.open(archive) as source, self.assertRaises(profile.InvalidProfile):
            profile.check_archive(source, 'volumes.tar', plan, m.STATE)
        with patch.object(m.shutil, 'disk_usage') as disk, self.assertRaises(m.MaintenanceError):
            disk.return_value.free = 1
            m.check_space(paths, [m.STATE])

    def test_restore_refuses_untracked_directories_and_requires_target_capacity(self):
        plan = self.host.inventory()
        with self.assertRaises(profile.InvalidProfile):
            profile.check_restore_destination(plan, m.STORAGE)
        for store in plan['volumes'][:2]:
            Path(store['path']).rmdir()
        with patch.object(profile.shutil, 'disk_usage') as disk:
            disk.return_value.free = 2 * profile.LIMIT
            with self.assertRaises(profile.InvalidProfile):
                profile.check_restore_destination(plan, m.STORAGE)
            disk.return_value.free = 3 * profile.LIMIT
            profile.check_restore_destination(plan, m.STORAGE)
            Path(plan['volumes'][0]['path']).symlink_to(m.STORAGE / 'absent')
            with self.assertRaises(profile.InvalidProfile):
                profile.check_restore_destination(plan, m.STORAGE)

    def test_archive_cannot_strip_inject_or_change_the_receipt(self):
        plan = self.host.inventory()
        archive = m.STATE.parent / 'host.tar'
        m.component(archive, [m.STATE])
        with tarfile.open(archive) as source:
            profile.check_archive(source, 'host.tar', plan, m.STATE)
            with self.assertRaises(profile.InvalidProfile):
                profile.check_archive(source, 'host.tar', {}, m.STATE)
            plan['monitoring']['namespaceUID'] = uid()
            with self.assertRaises(profile.InvalidProfile):
                profile.check_archive(source, 'host.tar', plan, m.STATE)
        self.receipt.unlink()
        m.component(archive, [m.STATE])
        with tarfile.open(archive) as source, self.assertRaises(profile.InvalidProfile):
            profile.check_archive(source, 'host.tar', plan, m.STATE)
