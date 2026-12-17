"""Ownership and cold storage contract for the optional, single-node profile.

Only a private host receipt authorizes maintenance. Never discover or adopt an
installation from live labels. Provisioning is deliberately separate.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat

NAMESPACE = 'observability'
RECEIPT = 'monitoring.json'
PENDING = 'monitoring.pending.json'
LABEL = 'platform.local/installation-id'
WRITERS = ('prometheus', 'loki', 'grafana', 'alloy')
CLAIMS = ('prometheus-data', 'loki-data')
LIMIT = 1024 ** 3  # Actual logical bytes per store, independent of local-path requests.
MAX_RECEIPT = 32768
SUPPORT = ('Service', 'ConfigMap', 'Secret', 'ServiceAccount', 'Role', 'RoleBinding', 'NetworkPolicy')
KINDS = 'replicasets,pods,horizontalpodautoscalers,ingresses,statefulsets,daemonsets,jobs,cronjobs,' + ','.join(SUPPORT)
UID = r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'


class InvalidProfile(ValueError):
    pass


def check(ok, reason):
    if not ok:
        raise InvalidProfile('monitoring ' + reason)


def validate(record, identity):
    check(isinstance(record, dict) and set(record) == {
        'schemaVersion', 'installationID', 'namespaceUID', 'deployments', 'volumes', 'resources'
    } and type(record['schemaVersion']) is int and record['schemaVersion'] == 1
        and record['installationID'] == identity['installationID'], 'receipt identity differs')
    deployments, volumes, resources = record['deployments'], record['volumes'], record['resources']
    check(isinstance(deployments, dict) and set(deployments) == set(WRITERS)
          and isinstance(volumes, dict) and set(volumes) == set(CLAIMS)
          and isinstance(resources, dict) and resources.keys() <= {
              kind + '/' + name for kind in SUPPORT for name in WRITERS}, 'resource set differs')
    uids = [record['namespaceUID']]
    for obj in [*deployments.values(), *resources.values()]:
        check(isinstance(obj, dict) and set(obj) == {'uid', 'sha256'}
              and isinstance(obj['sha256'], str) and re.fullmatch('[a-f0-9]{64}', obj['sha256']),
              'invalid resource fingerprint')
        uids.append(obj['uid'])
    for volume in volumes.values():
        check(isinstance(volume, dict) and set(volume) == {'uid', 'pvUID'}, 'invalid storage receipt')
        uids.extend(volume.values())
    check(all(isinstance(uid, str) and re.fullmatch(UID, uid) for uid in uids)
          and len(uids) == len(set(uids)), 'invalid or repeated UID')


def read(state, identity):
    path = state / RECEIPT
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    check(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1
          and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= MAX_RECEIPT, 'unsafe host receipt')
    record = json.loads(path.read_bytes())
    validate(record, identity)
    return record


def entries(record, storage):
    deployments = [{'namespace': NAMESPACE, 'name': name, 'uid': record['deployments'][name]['uid'],
                    'replicas': 1} for name in WRITERS]
    volumes = []
    for name in CLAIMS:
        item = record['volumes'][name]
        path = storage / ('pvc-' + item['uid'] + '_' + NAMESPACE + '_' + name)
        volumes.append({'namespace': NAMESPACE, 'name': name, **item, 'path': str(path)})
    return deployments, volumes


def validate_plan(plan, storage):
    expected = ([], [])
    if 'monitoring' in plan:
        validate(plan['monitoring'], plan['identity'])
        expected = entries(plan['monitoring'], storage)
    for key, items in zip(('deployments', 'volumes'), expected):
        actual = [d for d in plan[key] if d['namespace'] == NAMESPACE]
        check(len(actual) == len(items) and all(d in actual for d in items), 'snapshot inventory differs')


def fingerprint(obj):
    # Include admitted specs, labels and configuration, excluding generated
    # status, changing resource versions and the one field maintenance patches.
    content = {key: value for key, value in obj.items() if key not in ('metadata', 'status', 'apiVersion', 'kind')}
    content['labels'] = obj['metadata'].get('labels', {})
    content['annotations'] = {k: v for k, v in obj['metadata'].get('annotations', {}).items()
                              if k != 'deployment.kubernetes.io/revision'}
    if obj['kind'] == 'Deployment':
        content['spec'] = {key: value for key, value in obj['spec'].items() if key != 'replicas'}
    return {'uid': obj['metadata']['uid'],
            'sha256': hashlib.sha256(json.dumps(content, sort_keys=True, separators=(',', ':')).encode()).hexdigest()}


def owned(obj, record):
    meta = obj['metadata']
    check(not meta.get('deletionTimestamp') and meta.get('labels', {}).get(LABEL) == record['installationID'],
          'ownership label differs or deletion is pending')


def check_writer(obj, record, replicas):
    owned(obj, record)
    meta, spec = obj['metadata'], obj['spec']
    name = meta['name']
    check(meta['namespace'] == NAMESPACE and name in WRITERS and obj['kind'] == 'Deployment'
          and fingerprint(obj) == record['deployments'][name] and spec['replicas'] in replicas,
          'Deployment identity, specification or scale differs')
    check(spec['strategy']['type'] == 'Recreate', 'rolling monitor replacement is unsupported')
    check_pod(spec['template']['spec'], name)


def check_pod(pod, name):
    check(len(pod['containers']) == 1 and not pod.get('initContainers') and not pod.get('ephemeralContainers')
          and re.fullmatch(r'[^@\s]+@sha256:[0-9a-f]{64}', pod['containers'][0]['image'])
          and not any(pod.get(key) for key in ('hostPID', 'hostNetwork', 'hostIPC'))
          and not any('hostPath' in v for v in pod.get('volumes', [])), 'unsupported Pod template')
    claims = [v['persistentVolumeClaim']['claimName'] for v in pod.get('volumes', [])
              if 'persistentVolumeClaim' in v]
    expected = name + '-data'
    check(claims == ([expected] if expected in CLAIMS else []), 'unexpected writer storage')


def check_children(kube, record, deployments, held):
    items = kube('-n', NAMESPACE, 'get', KINDS, '-o', 'json')['items']
    owners = {d['metadata']['uid']: d for d in deployments}
    replicas, pods, resources = {}, [], {}
    active = set()
    for obj in items:
        meta, kind = obj['metadata'], obj['kind']
        name = meta['name']
        check(meta['namespace'] == NAMESPACE, 'unexpected resource namespace')
        if (kind, name) in (('ConfigMap', 'kube-root-ca.crt'), ('ServiceAccount', 'default')):
            continue
        if kind in ('ReplicaSet', 'Pod'):
            refs = [ref for ref in meta.get('ownerReferences', []) if ref.get('controller')]
            check(len(refs) == 1, 'unexpected controller owner')
            if kind == 'ReplicaSet':
                owner = owners.get(refs[0]['uid'])
                check(refs[0]['kind'] == 'Deployment' and owner and refs[0]['name'] == owner['metadata']['name'],
                      'unowned ReplicaSet')
                if obj['spec']['replicas']:
                    check(not held and obj['spec']['replicas'] == 1 and refs[0]['uid'] not in active,
                          'unexpected active ReplicaSet')
                    active.add(refs[0]['uid'])
                    replicas[meta['uid']] = owner
            else:
                check(not held and refs[0]['kind'] == 'ReplicaSet', 'unowned or active Pod')
                pods.append((refs[0]['uid'], obj['spec']))
            continue
        check(kind in SUPPORT, 'unsupported controller or route')
        owned(obj, record)
        if kind == 'Service':
            check(obj['spec']['type'] == 'ClusterIP' and not obj['spec'].get('externalIPs'), 'external Service')
        resources[kind + '/' + name] = fingerprint(obj)
    check(resources == record['resources'], 'supporting resource drift')
    seen = set()
    for parent, pod in pods:
        check(parent in replicas and parent not in seen, 'foreign or duplicate Pod')
        seen.add(parent)
        owner = replicas[parent]
        check_pod(pod, owner['metadata']['name'])
        check(pod['containers'][0]['image'] == owner['spec']['template']['spec']['containers'][0]['image'],
              'unexpected running image')


def store_directory(path):
    return not path.is_symlink() and path.is_dir()


def verify(kube, record, namespace, deployments, claims, storage, *, scale=(1,)):
    """Revalidate the complete profile on either side of the writer hold."""
    check((namespace is None) == (record is None), 'namespace and private receipt disagree')
    if record is None:
        check(not deployments and not claims, 'resources without a private receipt')
        return
    owned(namespace, record)
    check(namespace['metadata']['uid'] == record['namespaceUID'], 'namespace replaced')
    check(sorted(d['metadata']['name'] for d in deployments) == sorted(WRITERS)
          and sorted(c['metadata']['name'] for c in claims) == sorted(CLAIMS), 'unexpected workload or PVC set')
    for deployment in deployments:
        check_writer(deployment, record, scale)
    for item in entries(record, storage)[1]:
        claim = next(c for c in claims if c['metadata']['name'] == item['name'])
        owned(claim, record)
        spec = claim['spec']
        check(claim['metadata']['uid'] == item['uid'] and claim['status']['phase'] == 'Bound'
              and spec['storageClassName'] == 'local-path' and spec['accessModes'] == ['ReadWriteOnce']
              and spec['resources']['requests']['storage'] == '1Gi' and spec.get('volumeMode') == 'Filesystem',
              'unsupported claim or storage budget')
        pv = kube('get', 'pv', spec['volumeName'], '-o', 'json')
        volume = pv['spec']
        ref = volume['claimRef']
        path = Path(item['path'])
        check(pv['metadata']['uid'] == item['pvUID'] and not pv['metadata'].get('deletionTimestamp')
              and volume['storageClassName'] == 'local-path' and volume['capacity']['storage'] == '1Gi'
              and (ref['namespace'], ref['name'], ref['uid']) == (NAMESPACE, item['name'], item['uid'])
              and volume.get('local', volume.get('hostPath', {})).get('path') == str(path)
              and store_directory(path), 'volume identity or path differs')
    check_children(kube, record, deployments, scale == (0,))


def check_usage(plan, walk):
    for item in plan['volumes']:
        if item['namespace'] == NAMESPACE:
            path = Path(item['path'])
            reserved = path / '.maintenance'
            check(store_directory(path) and not reserved.exists() and not reserved.is_symlink(),
                  'unsafe or reserved store path')
            size = sum(real.stat().st_size for _, real in walk(path, path.resolve()) if real.is_file())
            check(size <= LIMIT, 'store exceeds the cold snapshot budget')


def check_restore_destination(plan, storage):
    # A fresh K3s inventory cannot prove that unused paths on disk are empty.
    # Run before entering the restartable replacement phase, never on a retry
    # after that phase has already written some of the verified source files.
    if 'monitoring' not in plan:
        return
    check(store_directory(storage), 'unsafe target storage')
    for item in plan['volumes']:
        if item['namespace'] == NAMESPACE:
            path = Path(item['path'])
            check(not path.exists() and not path.is_symlink(), 'restore would overwrite an existing store')
    check(shutil.disk_usage(storage).free > len(CLAIMS) * LIMIT + 128 * 1024**2,
          'insufficient target capacity for both stores')


def check_archive(archive, kind, plan, state):
    """Check receipt, roots and actual bytes before any target replacement."""
    if kind == 'host.tar':
        name = str(state / RECEIPT).lstrip('/')
        check((name in archive.getnames()) == ('monitoring' in plan), 'archived receipt presence differs')
        if 'monitoring' in plan:
            entry = archive.getmember(name)
            check(entry.isfile() and entry.uid == os.geteuid() and entry.mode == 0o600
                  and entry.size <= MAX_RECEIPT and json.load(archive.extractfile(entry)) == plan['monitoring'],
                  'archived receipt differs from snapshot')
    if kind == 'volumes.tar' and 'monitoring' in plan:
        for volume in plan['volumes']:
            if volume['namespace'] != NAMESPACE:
                continue
            root = volume['path'].lstrip('/')
            check(root in archive.getnames() and archive.getmember(root).isdir(), 'store missing from snapshot')
            size = sum(e.size for e in archive.getmembers() if e.name.startswith(root + '/'))
            check(size <= LIMIT, 'snapshot store exceeds the recovery budget')
