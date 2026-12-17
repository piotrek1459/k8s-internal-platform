"""Exercise the real maintenance scales and PV mappings on disposable K3s."""
import json
from pathlib import Path
import secrets
import sys
import tempfile
from unittest.mock import patch

from support import ROOT


def writer_lifecycle(case):
    e = case.e
    if not e.owns_cluster:
        raise RuntimeError('Monitoring lifecycle requires an owned disposable cluster')
    sys.path.insert(0, str(ROOT / 'installer'))
    try:
        import maintenance as m
        import monitoring as profile
    finally:
        sys.path.pop(0)
    ns = profile.NAMESPACE
    identity = {'installationID': secrets.token_hex(6), 'nodeName': 'k3d-' + e.name + '-server-0'}
    labels = {profile.LABEL: identity['installationID']}
    image = e.image('v1')

    class Cluster(m.Host):
        def kube(self, *args):
            # The broker fence has a separate case. Never stop unrelated Pods,
            # services or the host when exercising this four-writer plan.
            if args[:2] in (('-n', 'platform-system'), ('-n', 'platform-apps')):
                case.assertEqual(args[2], 'wait')
                return
            raw = e.kubectl(*args).stdout.strip()
            return json.loads(raw) if raw.startswith('{') else raw

        def service(self, action, name):
            case.assertEqual(name, 'k3s')

        def assert_stopped(self):
            case.assertFalse(self.kube('-n', ns, 'get', 'pods', '-o', 'json')['items'])

    def on_node(script, path):
        return e.run('docker', 'exec', identity['nodeName'], 'sh', '-ec', script,
                     'fixture', str(path), private=True).returncode == 0

    def storage(path):
        return on_node('test -d "$1" && test ! -L "$1"', path)

    host = Cluster()
    with tempfile.TemporaryDirectory() as work, patch.object(m, 'STATE', Path(work)), \
            patch.object(profile, 'store_directory', storage), patch.object(m, 'run'), patch.object(m, 'unfence'):
        empty = {'identity': identity, 'home': None, 'deployments': [], 'volumes': []}
        host.verify_monitoring(empty, (1,))

        def create(kind, name, spec=None, **extra):
            resource = {'kind': kind, 'apiVersion': 'apps/v1' if kind == 'Deployment' else 'v1',
                        'metadata': {'name': name, 'labels': labels}, **extra}
            if kind != 'Namespace':
                resource['metadata']['namespace'] = ns
            if spec is not None:
                resource['spec'] = spec
            file = Path(work) / 'object.json'
            file.write_text(json.dumps(resource))
            return host.kube('create', '-f', file, '-o', 'json')

        namespace = create('Namespace', ns)
        uid = namespace['metadata']['uid']
        try:
            with case.assertRaises(profile.InvalidProfile):
                host.verify_monitoring(empty, (1,))
            for name in profile.CLAIMS:
                create('PersistentVolumeClaim', name, {'storageClassName': 'local-path',
                       'accessModes': ['ReadWriteOnce'], 'resources': {'requests': {'storage': '1Gi'}}})
            for name in profile.WRITERS:
                selector = {'app': name, **labels}
                # Digest-pinned HTTP stand-ins exercise writer ownership only.
                container = {'name': name, 'image': image, 'imagePullPolicy': 'IfNotPresent'}
                pod = {'automountServiceAccountToken': False, 'containers': [container]}
                if name + '-data' in profile.CLAIMS:
                    pod['volumes'] = [{'name': 'data', 'persistentVolumeClaim': {'claimName': name + '-data'}}]
                    container['volumeMounts'] = [{'name': 'data', 'mountPath': '/data'}]
                create('Deployment', name, {'replicas': 1, 'strategy': {'type': 'Recreate'},
                       'selector': {'matchLabels': selector}, 'template': {'metadata': {'labels': selector}, 'spec': pod}})
            for name in profile.WRITERS:
                e.kubectl('-n', ns, 'rollout', 'status', 'deployment/' + name, '--timeout=120s')
            controllers = host.kube('-n', ns, 'get', 'deployments', '-o', 'json')['items']
            stores = {}
            for claim in host.kube('-n', ns, 'get', 'pvc', '-o', 'json')['items']:
                volume = host.kube('get', 'pv', claim['spec']['volumeName'], '-o', 'json')
                stores[claim['metadata']['name']] = {'uid': claim['metadata']['uid'], 'pvUID': volume['metadata']['uid']}
            config = create('ConfigMap', 'loki', data={'fixture': 'original'})
            record = {'schemaVersion': 1, 'namespaceUID': uid, 'installationID': identity['installationID'],
                      'deployments': {d['metadata']['name']: profile.fingerprint(d) for d in controllers},
                      'volumes': stores, 'resources': {'ConfigMap/loki': profile.fingerprint(config)}}
            m.atomic(m.STATE / profile.RECEIPT, json.dumps(record).encode())
            writers, volumes = profile.entries(record, m.STORAGE)
            plan = dict(empty, monitoring=record, deployments=writers, volumes=volumes)
            host.verify_monitoring(plan, (1,))
            for volume in volumes:
                on_node('test ! -e "$1/marker" && echo retained > "$1/marker"', volume['path'])
            extra = create('ConfigMap', 'unexpected', data={'fixture': 'foreign'})
            with case.assertRaises(profile.InvalidProfile):
                host.quiesce(plan)
            case.assertEqual(len(host.kube('-n', ns, 'get', 'pods', '-o', 'json')['items']), 4)
            e.kubectl('-n', ns, 'delete', 'configmap', extra['metadata']['name'])
            host.quiesce(plan)
            host.verify_monitoring(plan, (0,))
            e.kubectl('-n', ns, 'patch', 'configmap', 'loki', '--type=merge', '-p', '{"data":{"fixture":"changed"}}')
            with case.assertRaises(profile.InvalidProfile):
                host.resume(plan)
            host.assert_stopped()
            e.kubectl('-n', ns, 'patch', 'configmap', 'loki', '--type=merge', '-p', '{"data":{"fixture":"original"}}')
            host.resume(plan)
            host.verify_monitoring(plan, (1,))
            for volume in volumes:
                on_node('test "$(cat "$1/marker")" = retained', volume['path'])
        finally:
            # UID precondition prevents removal of a replacement namespace.
            options = Path(work) / 'delete.json'
            options.write_text(json.dumps({'apiVersion': 'v1', 'kind': 'DeleteOptions', 'preconditions': {'uid': uid}}))
            e.kubectl('delete', '--raw', '/api/v1/namespaces/' + ns, '-f', options)
            e.kubectl('wait', '--for=delete', 'namespace/' + ns, '--timeout=120s')
        (m.STATE / profile.RECEIPT).unlink()
        host.verify_monitoring(empty, (1,))
    e.record('Four owned fixture Deployments stopped and resumed on K3s. Two local-path stores retained markers. '
             'Foreign objects and held configuration drift refused. UID-guarded namespace cleanup verified.')
