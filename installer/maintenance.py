#!/usr/bin/env python3
"""Root maintenance for the owned single-node, SQLite-backed K3s installation."""
import argparse
import base64
import contextlib
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

import monitoring
from recovery import COMPONENTS, InvalidBackup, verify_payload

STATE = Path('/etc/k8s-internal-platform')
TOOLS = Path('/usr/local/lib/k8s-internal-platform')
WORK = Path('/var/lib/k8s-internal-platform-maintenance')
STORAGE = Path('/var/lib/rancher/k3s/storage')
SERVER = Path('/var/lib/rancher/k3s/server')
HOST_PATHS = ('etc/k8s-internal-platform', 'etc/rancher/k3s', 'etc/rancher/node/password',
              'etc/NetworkManager/conf.d/90-k8s-internal-platform.conf',
              'etc/systemd/system/platform-network.service')


class MaintenanceError(ValueError):
    pass


def require(value, message):
    if not value:
        raise MaintenanceError(message)


def private_directory(path):
    require(not path.is_symlink(), 'private directory is a symbolic link')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    s = path.stat()
    require(s.st_uid == os.geteuid() and stat.S_ISDIR(s.st_mode) and not s.st_mode & 0o077,
            'private directory ownership or permissions are unsafe')


def atomic(path, data, mode=0o600):
    fd, temp = tempfile.mkstemp(prefix='.write-', dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temp, path)
        syncdir(path.parent)
    finally:
        Path(temp).unlink(missing_ok=True)


def publish_bytes(path, data):
    fd,temp=tempfile.mkstemp(prefix='.publish-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.link(temp,path);syncdir(path.parent)
    finally:Path(temp).unlink(missing_ok=True)


def syncdir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def sha256(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''): result.update(block)
    return result.hexdigest()


def run(args, timeout=180, **kw):
    # Never echo command output/arguments: Kubernetes/age diagnostics can contain
    # configuration values, tokens, private filenames or Secret content.
    result = subprocess.run(list(map(str, args)), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout, **kw)
    require(result.returncode == 0, 'external command failed: ' + Path(args[0]).name)
    return result.stdout


def validate_journal(data):
    require(isinstance(data,dict) and {'formatVersion','kind','phase','id','plan','startedAt'} <= set(data), 'invalid maintenance journal')
    if data['kind'] == 'upgrade':
        # Older source helpers may be restored during recovery; the stable
        # coordinator and startup guard live outside that restored tool set.
        sys.path.append('/usr/local/lib/k8s-internal-platform-upgrade')
        from upgrade_transaction import validate_upgrade_journal
        return validate_upgrade_journal(data)
    require(data['formatVersion']==1 and data['kind'] in ('backup','restore') and
            data['phase'] in ('fencing','quiescing','copying','encrypting','restoring','resuming','complete') and
            isinstance(data['id'],str) and re.fullmatch(r'[0-9a-f]{32}',data['id']) and isinstance(data['plan'],dict), 'invalid maintenance state')
    require(not (data['kind']=='backup' and data['phase']=='restoring') and
            not (data['kind']=='restore' and data['phase'] in ('copying','encrypting')), 'invalid maintenance phase')
    return data


class Journal:
    def __init__(self, directory):
        private_directory(directory)
        self.directory = directory
        self.path = directory / 'journal.json'
        self.fd = os.open(directory/'lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        s = os.fstat(self.fd)
        require(s.st_uid == os.geteuid() and stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and not s.st_mode & 0o077,
                'maintenance lock ownership is unsafe')
        try: fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self.fd)
            raise MaintenanceError('another maintenance command is running') from None
        self.data = self.read()

    def read(self):
        require(not self.path.is_symlink(), 'journal is a symbolic link')
        if not self.path.exists(): return None
        require(not self.path.is_symlink() and self.path.stat().st_uid == os.geteuid()
                and not self.path.stat().st_mode & 0o077, 'maintenance journal ownership is unsafe')
        require(self.path.stat().st_size <= 8*1024*1024, 'journal too large')
        return validate_journal(json.loads(self.path.read_text()))

    def save(self, **fields):
        self.data.update(fields)
        atomic(self.path, (json.dumps(self.data, sort_keys=True)+'\n').encode())

    def begin(self, kind, plan, untouched=False):
        require(not self.data or self.data['phase'] == 'complete', 'interrupted maintenance requires resume')
        self.data = {'formatVersion': 1, 'kind': kind, 'phase': 'fencing',
                     'id': secrets.token_hex(16), 'plan': plan, 'startedAt': time.time(), 'untouched': untouched}
        self.save()

    def close(self): os.close(self.fd)


def boot_allowed(directory=WORK, owner=0):
    path = directory/'journal.json'
    require(not path.is_symlink(), 'journal is a symbolic link')
    if not path.exists(): return True
    require(not path.is_symlink() and path.stat().st_uid == owner and not path.stat().st_mode & 0o077,
            'unsafe maintenance boot journal')
    data = validate_journal(json.loads(path.read_text()))
    return data['phase'] in ('resuming', 'complete')


def public_gateway_tls():
    return {'tls': {'certificates': [{'certFile': '/certificates/tls.crt', 'keyFile': '/certificates/tls.key'}],
                    'options': {'default': {'minVersion': 'VersionTLS12', 'sniStrict': True}}}}


def public_gateway_args():
    return ['--global.checknewversion=false', '--global.sendanonymoususage=false',
            '--api.dashboard=false', '--api.insecure=false', '--entrypoints.public.address=:8443',
            '--entrypoints.public.http.tls=true', '--entrypoints.public.forwardedheaders.insecure=false',
            '--providers.file.directory=/configuration', '--providers.file.watch=true', '--providers.kubernetesingress=true',
            '--providers.kubernetesingress.ingressclass=platform-public',
            '--providers.kubernetesingress.namespaces=platform-apps',
            '--providers.kubernetesingress.labelselector=app.kubernetes.io/part-of=k8s-internal-platform,platform.local/visibility=public',
            '--providers.kubernetesingress.nativelbbydefault=true',
            '--providers.kubernetesingress.allowexternalnameservices=false',
            '--providers.kubernetesingress.allowemptyservices=false', '--entrypoints.health.address=:9000',
            '--ping=true', '--ping.entrypoint=health']


def public_gateway_rules():
    return [{'apiGroups': [''], 'resources': ['services', 'secrets'], 'verbs': ['get', 'list', 'watch']},
            {'apiGroups': ['discovery.k8s.io'], 'resources': ['endpointslices'], 'verbs': ['get', 'list', 'watch']},
            {'apiGroups': ['networking.k8s.io'], 'resources': ['ingresses'], 'verbs': ['get', 'list', 'watch']}]


def public_gateway_cluster_rules():
    return [{'apiGroups': ['networking.k8s.io'], 'resources': ['ingressclasses'], 'verbs': ['get', 'list', 'watch']},
            {'apiGroups': [''], 'resources': ['nodes'], 'verbs': ['get', 'list', 'watch']}]


def validate_public_gateway_config(config, identity):
    require(isinstance(config, dict) and set(config) == {
        'schemaVersion', 'stage', 'installationID', 'appsNamespace', 'tlsSecretName', 'image'},
        'invalid public gateway foundation descriptor')
    require(type(config['schemaVersion']) is int and config['schemaVersion'] == 1 and config['stage'] == 'foundation' and
            config['installationID'] == identity['installationID'] and
            isinstance(config['installationID'], str) and re.fullmatch(r'[0-9a-f]{12}', config['installationID']) and
            config['appsNamespace'] == 'platform-apps', 'public gateway installation configuration differs')
    require(isinstance(config['tlsSecretName'], str) and len(config['tlsSecretName']) <= 63 and
            re.fullmatch(r'[a-z0-9](?:[-a-z0-9]*[a-z0-9])?', config['tlsSecretName']) and
            config['tlsSecretName'] != 'platform-private-tls' and isinstance(config['image'], str) and
            re.fullmatch(r'docker\.io/library/traefik@sha256:[0-9a-f]{64}', config['image']),
            'public gateway image or TLS reference is invalid')


def validate_public_gateway_plan(public, plan):
    require(isinstance(public, dict) and set(public) == {'configuration', 'resources', 'certificateSHA256'},
            'invalid public gateway snapshot')
    validate_public_gateway_config(public['configuration'], plan['identity'])
    resources = public['resources']
    require(isinstance(resources, dict) and set(resources) == {
        'deployment', 'configuration', 'service', 'account', 'role', 'binding', 'clusterRole', 'clusterBinding', 'class', 'tls'} and
        all(isinstance(uid, str) and re.fullmatch(r'[0-9a-f-]{36}', uid) for uid in resources.values()) and
        isinstance(public['certificateSHA256'], str) and re.fullmatch(r'[0-9a-f]{64}', public['certificateSHA256']),
        'invalid public gateway snapshot identities')
    deployments = [d for d in plan['deployments'] if d['namespace'] == 'platform-system' and d['name'] == 'platform-public']
    require(len(deployments) == 1 and deployments[0]['uid'] == resources['deployment'],
            'public gateway snapshot Deployment differs')


def resume_order(d):
    if d['namespace'] == monitoring.NAMESPACE:
        return (2, monitoring.WRITERS.index(d['name']))
    if d['namespace'] == 'platform-system':
        return (1, {'platform': 0, 'platform-private': 1, 'platform-public': 2}[d['name']])
    return (0, 0)


class Host:
    def kube(self, *args):
        raw = run([TOOLS/'kubectl', '--kubeconfig=/etc/rancher/k3s/k3s.yaml', *args], timeout=180)
        return json.loads(raw) if raw.strip().startswith((b'{', b'[')) else raw

    def service(self, action, name): run(['/bin/systemctl', action, name])

    def public_gateway(self, deployment, identity):
        """Accept only the installer-owned, in-cluster M6 A foundation."""
        def owned(obj, namespace, helm=True):
            meta = obj['metadata']; labels = meta.get('labels', {})
            require(meta.get('namespace', '') == namespace and
                    labels.get('app.kubernetes.io/part-of') == 'k8s-internal-platform' and
                    labels.get('app.kubernetes.io/component') == 'public-gateway' and
                    labels.get('platform.local/installation-id') == identity['installationID'],
                    'public gateway ownership differs')
            if helm:
                annotations = meta.get('annotations', {})
                require(labels.get('app.kubernetes.io/instance') == 'platform' and
                        annotations.get('meta.helm.sh/release-name') == 'platform' and
                        annotations.get('meta.helm.sh/release-namespace') == 'platform-system',
                        'public gateway release ownership differs')
            uid = meta.get('uid', '')
            require(isinstance(uid, str) and re.fullmatch(r'[0-9a-f-]{36}', uid), 'invalid public gateway resource identity')
            return uid

        resources = {'deployment': owned(deployment, 'platform-system')}
        objects = {}
        for key, kind, namespace, name in (
                ('configuration', 'configmap', 'platform-system', 'platform-public'),
                ('service', 'service', 'platform-system', 'platform-public'),
                ('account', 'serviceaccount', 'platform-system', 'platform-public'),
                ('role', 'role', 'platform-apps', 'platform-public-read'),
                ('binding', 'rolebinding', 'platform-apps', 'platform-public-read'),
                ('clusterRole', 'clusterrole', '', 'platform-public-read'),
                ('clusterBinding', 'clusterrolebinding', '', 'platform-public-read'),
                ('class', 'ingressclass', '', 'platform-public')):
            args = ['-n', namespace] if namespace else []
            obj = self.kube(*args, 'get', kind, name, '-o', 'json')
            require(obj['metadata']['name'] == name, 'public gateway resource name differs')
            resources[key] = owned(obj, namespace); objects[key] = obj
        data = objects['configuration'].get('data', {})
        require(set(data) == {'foundation.json', 'dynamic.yaml'} and len(data['foundation.json']) <= 4096,
                'invalid public gateway configuration')
        config = json.loads(data['foundation.json'])
        validate_public_gateway_config(config, identity)
        require(json.loads(data['dynamic.yaml']) == public_gateway_tls(), 'public gateway TLS/routing configuration differs')
        spec = deployment['spec']['template']['spec']; containers = spec.get('containers', [])
        require(len(containers) == 1 and not spec.get('initContainers') and not spec.get('hostNetwork') and
                not spec.get('hostPID') and not spec.get('hostIPC') and spec.get('serviceAccountName') == 'platform-public' and
                spec.get('automountServiceAccountToken') is True, 'unsupported public gateway workload')
        c = containers[0]
        require(c['image'] == config['image'] and c.get('name') == 'ingress' and
                c.get('args') == public_gateway_args() and not c.get('command') and not c.get('env') and
                not c.get('envFrom') and not any(p.get('hostPort') for p in c.get('ports', [])),
                'public gateway runtime configuration differs')
        security = c.get('securityContext', {})
        pod_security = spec.get('securityContext', {})
        # Container fields override Pod security settings. Validate both exact
        # contexts so an added runAsUser/runAsNonRoot/procMount cannot bypass
        # the owned non-root profile while retaining its Pod-level labels.
        require(security == {'allowPrivilegeEscalation': False, 'readOnlyRootFilesystem': True,
                             'capabilities': {'drop': ['ALL']}} and
                pod_security == {'runAsNonRoot': True, 'runAsUser': 65532, 'runAsGroup': 65532,
                                 'fsGroup': 65532, 'seccompProfile': {'type': 'RuntimeDefault'}},
                'public gateway hardening differs')
        require(spec.get('volumes') == [
            {'name': 'configuration', 'configMap': {'name': 'platform-public', 'defaultMode': 420,
             'items': [{'key': 'dynamic.yaml', 'path': 'dynamic.yaml'}]}},
            {'name': 'certificates', 'secret': {'secretName': config['tlsSecretName'], 'defaultMode': 288}}],
            'public gateway volume mapping differs')
        require(c.get('volumeMounts') == [
            {'name': 'configuration', 'mountPath': '/configuration', 'readOnly': True},
            {'name': 'certificates', 'mountPath': '/certificates', 'readOnly': True}],
            'public gateway mount mapping differs')
        selector = {'app.kubernetes.io/name': 'platform-public', 'app.kubernetes.io/instance': 'platform'}
        require(deployment['spec']['selector']['matchLabels'] == selector and
                all(deployment['spec']['template']['metadata']['labels'].get(k) == v for k, v in selector.items()),
                'public gateway selector differs')
        service = objects['service']['spec']
        require(service.get('type') == 'ClusterIP' and not service.get('externalIPs') and not service.get('externalName') and
                not service.get('loadBalancerIP') and service.get('selector') == selector and
                service.get('ports') == [{'name': 'https', 'port': 443, 'protocol': 'TCP', 'targetPort': 'https'}],
                'public gateway is not the ClusterIP foundation')
        require(objects['class']['spec'] == {'controller': 'traefik.io/ingress-controller'} and
                objects['class']['metadata'].get('annotations', {}).get('ingressclass.kubernetes.io/is-default-class') != 'true',
                'public gateway class differs')
        require(objects['role']['rules'] == public_gateway_rules() and
                objects['clusterRole']['rules'] == public_gateway_cluster_rules(), 'public gateway permissions differ')
        for key, kind in (('binding', 'Role'), ('clusterBinding', 'ClusterRole')):
            obj = objects[key]
            require(obj.get('roleRef') == {'apiGroup': 'rbac.authorization.k8s.io', 'kind': kind, 'name': 'platform-public-read'} and
                    obj.get('subjects') == [{'kind': 'ServiceAccount', 'name': 'platform-public', 'namespace': 'platform-system'}],
                    'public gateway binding differs')
        tls = self.kube('-n', 'platform-system', 'get', 'secret', config['tlsSecretName'], '-o', 'json')
        resources['tls'] = owned(tls, 'platform-system', helm=False)
        require(tls['metadata']['name'] == config['tlsSecretName'] and tls.get('type') == 'kubernetes.io/tls' and
                set(tls.get('data', {})) == {'tls.crt', 'tls.key'}, 'public gateway TLS identity differs')
        certificate = base64.b64decode(tls['data']['tls.crt'], validate=True)
        require(certificate and base64.b64decode(tls['data']['tls.key'], validate=True), 'public gateway TLS material is empty')
        return {'configuration': config, 'resources': resources, 'certificateSHA256': hashlib.sha256(certificate).hexdigest()}

    def identity(self):
        require((STATE/'owner').read_text().strip() == 'piotrek1459/k8s-internal-platform', 'installation is not owned')
        env = dict(line.split('=', 1) for line in (STATE/'release.env').read_text().splitlines())
        require(re.fullmatch(r'[0-9a-f]{40}', env.get('PLATFORM_COMMIT', '')), 'release lacks maintenance provenance; install a maintenance-capable release')
        if (STATE/'home.json').exists():
            installation = json.loads((STATE/'home.json').read_text())['installationID']
        else:
            installation = json.loads((STATE/'maintenance-identity.json').read_text())['installationID']
        return {'platformVersion': env['PLATFORM_VERSION'], 'platformCommit': env['PLATFORM_COMMIT'],
                'k3sVersion': env['K3S_VERSION'], 'architecture': env['PLATFORM_ARCH'],
                'nodeName': run(['/bin/hostname']).decode().strip().lower(), 'installationID': installation}

    def inventory(self):
        pending = STATE / monitoring.PENDING
        require(not pending.exists() and not pending.is_symlink(),
                'finish incomplete monitoring provisioning or removal before maintenance')
        identity = self.identity()
        nodes = self.kube('get', 'nodes', '-o', 'json')['items']
        require(len(nodes) == 1 and nodes[0]['metadata']['name'] == identity['nodeName']
                and nodes[0]['status']['nodeInfo']['kubeletVersion'] == identity['k3sVersion'], 'unsupported node/version layout')
        require((SERVER/'db/state.db').is_file() and not (SERVER/'db/etcd').exists(), 'only the single-node SQLite datastore is supported')
        for process in Path('/proc').iterdir():
            if not process.name.isdigit(): continue
            try:
                args = (process/'cmdline').read_bytes().split(b'\0')
                if args and Path(os.fsdecode(args[0])).name.startswith('k3s'):
                    require(not any(b'datastore-endpoint' in a for a in args), 'external datastore is unsupported')
                    require(not any(x.startswith(b'K3S_DATASTORE_ENDPOINT=') and x.split(b'=', 1)[1]
                                    for x in (process/'environ').read_bytes().split(b'\0')), 'external datastore is unsupported')
            except (FileNotFoundError, ProcessLookupError, PermissionError): continue
        for kind in ('statefulsets', 'daemonsets', 'jobs', 'cronjobs'):
            require(not self.kube('get', kind, '-A', '-o', 'json')['items'], 'unmanaged controllers prevent maintenance')
        namespaces = {n['metadata']['name']: n for n in self.kube('get', 'namespaces', '-o', 'json')['items']}
        record = monitoring.read(STATE, identity)
        namespace = namespaces.pop(monitoring.NAMESPACE, None)
        require(namespaces.keys() <= {'default','kube-system','kube-public','kube-node-lease','platform-system','platform-apps'}, 'unmanaged namespace prevents maintenance')
        deployments = self.kube('get', 'deployments', '-A', '-o', 'json')['items']
        claims = self.kube('get', 'pvc', '-A', '-o', 'json')['items']
        def monitored(items):
            return [item for item in items if item['metadata']['namespace'] == monitoring.NAMESPACE]
        monitoring.verify(self.kube, record, namespace, monitored(deployments), monitored(claims), STORAGE)
        public = None
        saved, volumes = monitoring.entries(record, STORAGE) if record else ([], [])
        for d in deployments:
            ns = d['metadata']['namespace']; name = d['metadata']['name']
            if ns == monitoring.NAMESPACE: continue
            allowed = (ns == 'kube-system' and name in ('coredns','metrics-server','local-path-provisioner')) or (ns == 'platform-system' and name in ('platform','platform-private'))
            if ns == 'platform-system' and name == 'platform-public':
                public = self.public_gateway(d, identity)
                allowed = True
            if ns == 'platform-apps':
                app = d['metadata'].get('labels', {}).get('platform.local/app-id', '')
                allowed = bool(app) and name == 'app-'+app.replace('_','-')
            require(allowed, 'unmanaged Deployment prevents maintenance')
            if ns != 'kube-system': saved.append({'namespace':ns,'name':name,'uid':d['metadata']['uid'],'replicas':d['spec'].get('replicas',1)})
        for c in claims:
            if c['metadata']['namespace'] == monitoring.NAMESPACE: continue
            ns = c['metadata']['namespace']; name = c['metadata']['name']; uid = c['metadata']['uid']
            require((ns == 'platform-system' and name == 'platform-metadata') or (ns == 'platform-apps' and c['metadata'].get('labels',{}).get('platform.local/volume-id')), 'unmanaged PVC prevents maintenance')
            item = {'namespace':ns,'name':name,'uid':uid,'path':None,'pvUID':None}
            if c['status']['phase'] == 'Bound':
                pv = self.kube('get','pv',c['spec']['volumeName'],'-o','json')
                require(pv['spec']['claimRef']['uid'] == uid and pv['spec'].get('storageClassName') == 'local-path', 'unsupported PV identity/class')
                path = Path(pv['spec'].get('local',pv['spec'].get('hostPath',{})).get('path',''))
                require(path.parent == STORAGE and path.name.startswith('pvc-'+uid+'_') and not path.is_symlink() and path.is_dir(), 'unsupported volume path')
                item.update(path=str(path), pvUID=pv['metadata']['uid'])
            else: require(c['status']['phase'] == 'Pending' and not c['spec'].get('volumeName'), 'unresolved claim state')
            volumes.append(item)
        metadata = next((v for v in volumes if v['namespace']=='platform-system'), None)
        require(metadata and metadata['path'], 'metadata claim is not bound')
        db = Path(metadata['path'])/'platform.db'
        with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro', uri=True)) as con:
            require(con.execute('PRAGMA quick_check').fetchone()[0] == 'ok', 'platform database integrity failure')
            known_apps={r[0] for r in con.execute('SELECT id FROM applications WHERE deleted=0')}
            known_volumes={r[0]:r[1:] for r in con.execute('SELECT id,pvc_name,pvc_uid,creation_nonce FROM volumes WHERE deleted=0')}
            for d in deployments:
                if d['metadata']['namespace']=='platform-apps':
                    require(d['metadata'].get('labels',{}).get('platform.local/app-id') in known_apps, 'Deployment is not recorded by the platform')
            for c in claims:
                if c['metadata']['namespace']=='platform-apps':
                    volume_id=c['metadata'].get('labels',{}).get('platform.local/volume-id')
                    row=known_volumes.get(volume_id)
                    require(row and row[0]==c['metadata']['name'] and (not row[1] or row[1]==c['metadata']['uid']) and
                            row[2]==c['metadata'].get('annotations',{}).get('platform.local/creation-nonce'), 'PVC ownership differs from recorded intent')
            observed={(c['metadata']['name'],c['metadata']['uid']) for c in claims if c['metadata']['namespace']=='platform-apps'}
            require(all(not uid or (name,uid) in observed for name,uid,_ in known_volumes.values()),
                    'recorded PVC is missing from the cluster')
            schemas = [r[0] for r in con.execute('SELECT name FROM schema_migrations ORDER BY name')]
            charts = [list(r) for r in con.execute('SELECT DISTINCT chart_version,chart_artifact_digest FROM revisions WHERE frozen=1 ORDER BY chart_version,chart_artifact_digest')]
        home = json.loads((STATE/'home.json').read_text()) if (STATE/'home.json').exists() else None
        agent = None
        if home:
            import pwd
            u = pwd.getpwnam('kip-network'); agent = [u.pw_uid, u.pw_gid]
        plan = {'identity':identity,'deployments':saved,'volumes':volumes,'database':str(db),
                'schemas':schemas,'charts':charts,'capturedAt':None,'home':home,'agent':agent}
        if public is not None: plan['publicGateway'] = public
        if record:
            plan['monitoring'] = record
            monitoring.check_usage(plan, walk)
        return plan

    def verify_monitoring(self, plan, scale):
        # Recovery may be retried after a partial rollout. Accept zero or one
        # only during resumption. A cold snapshot requires every writer gone.
        record = monitoring.read(STATE, plan['identity'])
        require(record == plan.get('monitoring'), 'monitoring receipt changed during maintenance')
        ns = monitoring.NAMESPACE
        namespace = self.kube('get', 'namespace', ns, '--ignore-not-found', '-o', 'json') or None
        def items(kind):
            return self.kube('-n', ns, 'get', kind, '-o', 'json')['items'] if record else []
        monitoring.verify(self.kube, record, namespace, items('deployments'), items('pvc'), STORAGE, scale=scale)
        if record:
            monitoring.validate_plan(plan, STORAGE)

    def scale(self, d, replicas, *, receipt=None):
        current = self.kube('-n', d['namespace'], 'get', 'deployment', d['name'], '-o', 'json')
        require(current['metadata']['uid'] == d['uid'], 'Deployment identity changed')
        if d['namespace'] == monitoring.NAMESPACE:
            require(receipt, 'monitoring writer has no receipt')
            monitoring.check_writer(current, receipt, (0, 1))
        patch = [{'op':'test','path':'/metadata/uid','value':d['uid']},
                 {'op':'test','path':'/metadata/resourceVersion','value':current['metadata']['resourceVersion']},
                 {'op':'replace','path':'/spec/replicas','value':replicas}]
        self.kube('-n',d['namespace'],'patch','deployment',d['name'],'--type=json','-p',json.dumps(patch))

    def scale_writer(self, plan, deployment, replicas):
        if deployment['namespace'] == monitoring.NAMESPACE:
            self.scale(deployment, replicas, receipt=plan['monitoring'])
        else:
            self.scale(deployment, replicas)

    def quiesce(self, plan, before_stop=None):
        self.verify_monitoring(plan, (1,))
        if plan['home']: self.service('stop','platform-network')
        namespaces = ['platform-system', 'platform-apps']
        if 'monitoring' in plan:
            namespaces.insert(0, monitoring.NAMESPACE)
        writers = plan['deployments']
        if 'monitoring' in plan:
            writers = sorted(writers, key=resume_order, reverse=True)
        for d in writers:
            self.scale_writer(plan, d, 0)
        for ns in namespaces:
            self.kube('-n',ns,'wait','--for=delete','pod','--all','--timeout=180s')
        self.verify_monitoring(plan, (0,))
        if before_stop is not None: before_stop()
        self.service('stop','k3s')
        run(['/bin/bash','/usr/local/bin/k3s-killall.sh'])
        self.assert_stopped()

    def stop_all(self, plan):
        if plan['home']: self.service('stop','platform-network')
        self.service('stop','k3s')
        run(['/bin/bash','/usr/local/bin/k3s-killall.sh'])
        self.assert_stopped()

    def assert_stopped(self):
        active = subprocess.run(['/bin/systemctl','is-active','--quiet','k3s'],capture_output=True)
        require(active.returncode != 0, 'K3s is still active')
        for p in Path('/proc').iterdir():
            if not p.name.isdigit(): continue
            try:
                cmd = (p/'cmdline').read_bytes()
                require(not (b'containerd-shim' in cmd and b'k8s.io' in cmd), 'K3s containers are still running')
            except (FileNotFoundError, ProcessLookupError): continue

        roots = (str(SERVER)+'/', str(STORAGE)+'/')
        for process in Path('/proc').iterdir():
            if not process.name.isdigit(): continue
            try:
                for fd in (process/'fd').iterdir():
                    try: target=os.readlink(fd)
                    except FileNotFoundError: continue
                    require(not target.startswith(roots), 'a process still holds storage files')
            except (FileNotFoundError, ProcessLookupError): continue

    def resume_unmodified(self, plan):
        unfence(plan)
        self.service('start','k3s')
        self.kube('wait','--for=condition=Ready','node',plan['identity']['nodeName'],'--timeout=180s')
        if plan['home']: self.service('start','platform-network')

    def resume(self, plan):
        run(['/bin/systemctl','daemon-reload'])
        nm = Path('/etc/NetworkManager/conf.d/90-k8s-internal-platform.conf')
        if nm.exists(): run(['/usr/bin/nmcli','general','reload','conf'])
        self.service('start','k3s')
        self.kube('wait','--for=condition=Ready','node',plan['identity']['nodeName'],'--timeout=180s')
        self.verify_monitoring(plan, (0, 1))
        unfence(plan)
        for d in sorted(plan['deployments'], key=resume_order):
            self.scale_writer(plan, d, d['replicas'])
            if d['replicas']:
                self.kube('-n',d['namespace'],'rollout','status','deployment/'+d['name'],'--timeout=180s')
        if 'monitoring' in plan:
            self.verify_monitoring(plan, (1,))
        if plan['home']: self.service('start','platform-network')


def fence(plan, operation):
    path = Path(plan['database']).parent/'.maintenance'
    require(not path.is_symlink(), 'maintenance fence is a link')
    path.mkdir(exist_ok=True, mode=0o770)
    os.chown(path, 0, 65532); path.chmod(0o770)
    syncdir(path.parent)
    (path/'ack').unlink(missing_ok=True)
    atomic(path/'request', json.dumps(operation).encode(), 0o644)
    deadline = time.monotonic()+120
    while time.monotonic() < deadline:
        try:
            if json.loads((path/'ack').read_text()) == operation: break
        except (FileNotFoundError, json.JSONDecodeError): pass
        time.sleep(1)
    else: raise MaintenanceError('broker did not acknowledge mutation fence')
    deadline = time.monotonic()+390
    while time.monotonic() < deadline:
        with contextlib.closing(sqlite3.connect(Path(plan['database']).as_uri()+'?mode=ro',uri=True)) as con:
            require(not con.execute("SELECT 1 FROM operations WHERE state='needs_attention' LIMIT 1").fetchone(), 'unresolved operation prevents backup')
            require(not con.execute('SELECT 1 FROM secrets WHERE deleting=1 LIMIT 1').fetchone(), 'Secret cleanup prevents backup')
            if not con.execute("SELECT 1 FROM operations WHERE state NOT IN ('succeeded','failed') LIMIT 1").fetchone():
                require(not con.execute("SELECT 1 FROM volumes WHERE state IN ('deleting','deletion_blocked') LIMIT 1").fetchone(), 'volume reclamation prevents backup')
                return
        time.sleep(1)
    raise MaintenanceError('accepted operations did not drain')


def unfence(plan):
    path = Path(plan['database']).parent/'.maintenance'
    if path.exists():
        require(not path.is_symlink(), 'unsafe fence directory')
        for n in ('request','ack'): (path/n).unlink(missing_ok=True)
        for f in path.glob('ack-*'): f.unlink()
        path.rmdir()
    syncdir(path.parent)


def walk(path, boundary):
    # Canonicalize internal aliases only. Never follow links outside the selected
    # component roots, including arbitrary links written by an application.
    # Kine's live listener is runtime IPC, including during space preflight.
    # It must never enter a snapshot or be recreated by restore. Only the exact
    # owned server socket is excluded; arbitrary special files still fail closed.
    if path == SERVER/'kine.sock':
        st = path.lstat()
        require(stat.S_ISSOCK(st.st_mode) and st.st_uid == os.geteuid(),
                'unexpected Kine runtime socket identity')
        return
    resolved = path.resolve(strict=True)
    require(resolved == boundary or boundary in resolved.parents, 'component link escapes selected tree')
    require(not path.is_symlink() or resolved.is_file(), 'directory links are unsupported')
    st = resolved.stat()
    require(not st.st_mode & 0o4000 and (stat.S_ISDIR(st.st_mode) or not st.st_mode & 0o2000),
            'set-ID source member is unsupported')
    if resolved.is_dir():
        yield path, resolved
        for child in sorted(path.iterdir()):
            if child.name == '.maintenance' and child.parent == boundary: continue
            yield from walk(child, boundary)
    else:
        require(stat.S_ISREG(st.st_mode), 'special source file is unsupported')
        yield path, resolved


def component(destination, paths):
    with tarfile.open(destination, 'w', format=tarfile.PAX_FORMAT, dereference=True) as archive:
        for path in paths:
            boundary = path.resolve(strict=True)
            for logical, real in walk(path, boundary):
                name = str(logical).lstrip('/')
                item = archive.gettarinfo(str(real), arcname=name)
                if item.isdir(): archive.addfile(item)
                else:
                    with real.open('rb') as content: archive.addfile(item, content)


def pack(directory, plan):
    monitoring.check_usage(plan, walk)
    host = [Path('/')/n for n in HOST_PATHS if (Path('/')/n).exists()]
    component(directory/'host.tar', host)
    component(directory/'k3s.tar', [SERVER])
    component(directory/'volumes.tar', [Path(v['path']) for v in plan['volumes'] if v['path']])
    if 'monitoring' in plan:
        for kind in ('host.tar', 'volumes.tar'):
            with tarfile.open(directory / kind) as archive:
                monitoring.check_archive(archive, kind, plan, STATE)
    manifest = {**plan['identity'], 'formatVersion':1, 'plan':plan, 'components':{n:{'bytes':(directory/n).stat().st_size,'sha256':sha256(directory/n)} for n in COMPONENTS}}
    payload = directory/'payload.tar'
    with tarfile.open(payload,'w') as archive:
        raw = json.dumps(manifest).encode(); entry=tarfile.TarInfo('manifest.json');entry.size=len(raw);entry.mode=0o600
        archive.addfile(entry,io.BytesIO(raw))
        for name in sorted(COMPONENTS): archive.add(directory/name,arcname=name,recursive=False)
    with payload.open('rb') as source: verify_payload(source, plan['identity'], payload.stat().st_size)
    return payload


def check_space(paths, directories):
    total = sum(real.stat().st_size for p in paths for _,real in walk(p,p.resolve()) if real.is_file())
    # Conservative combined allowance when output/staging share a filesystem.
    for directory in directories:
        require(shutil.disk_usage(directory).free > 4*total + 128*1024*1024, 'insufficient backup/restore staging space')
    return total


def validate_plan(plan, manifest):
    fields = {'identity','deployments','volumes','database','schemas','charts','capturedAt','home','agent'}
    require(isinstance(plan,dict) and fields <= plan.keys() <= fields | {'publicGateway', 'monitoring'}, 'invalid snapshot plan')
    require(plan['identity']=={k:manifest[k] for k in plan['identity']} and len(plan['identity'])==6, 'snapshot identity mismatch')
    require(isinstance(plan['deployments'],list) and isinstance(plan['volumes'],list), 'invalid snapshot inventory')
    require(type(plan['capturedAt']) in (int,float) and plan['capturedAt']>0, 'missing recovery point')
    paths=[]; claims=set()
    for v in plan['volumes']:
        require(set(v)=={'namespace','name','uid','path','pvUID'},'invalid claim descriptor')
        require(v['namespace'] in ('platform-system','platform-apps',monitoring.NAMESPACE) and re.fullmatch(r'[0-9a-f-]{36}',v['uid']), 'invalid claim identity')
        require(v['uid'] not in claims,'duplicate claim');claims.add(v['uid'])
        if v['path']:
            path=Path(v['path']);require(path.parent==STORAGE and path.name.startswith('pvc-'+v['uid']+'_'), 'unsafe claim mapping');paths.append(path)
    require(len(paths)==len(set(paths)), 'duplicate volume path')
    metadata=[v for v in plan['volumes'] if v['namespace']=='platform-system']
    require(len(metadata)==1 and metadata[0]['name']=='platform-metadata' and metadata[0]['path'] and plan['database']==metadata[0]['path']+'/platform.db', 'invalid metadata mapping')
    names=set()
    for d in plan['deployments']:
        require(set(d)=={'namespace','name','uid','replicas'} and type(d['replicas']) is int and 0<=d['replicas']<=100, 'invalid replica descriptor')
        require((d['namespace']=='platform-system' and d['name'] in ('platform','platform-private','platform-public')) or
                d['namespace'] == monitoring.NAMESPACE or
                (d['namespace']=='platform-apps' and re.fullmatch(r'app-app-[0-9a-f]+',d['name'])), 'invalid Deployment mapping')
        key=(d['namespace'],d['name']); require(key not in names,'duplicate Deployment');names.add(key)
    monitoring.validate_plan(plan, STORAGE)
    require(('platform-system','platform') in names, 'broker missing from snapshot')
    if 'publicGateway' in plan:
        validate_public_gateway_plan(plan['publicGateway'], plan)
    else:
        require(('platform-system', 'platform-public') not in names, 'public gateway snapshot descriptor is missing')
    return paths


def allowed(name, kind, paths):
    if kind=='host.tar': return any(name==p or name.startswith(p+'/') for p in HOST_PATHS)
    if kind=='k3s.tar':
        runtime=str(SERVER/'kine.sock').lstrip('/')
        if name==runtime or name.startswith(runtime+'/'): return False
        return name==str(SERVER).lstrip('/') or name.startswith(str(SERVER).lstrip('/')+'/')
    return any(name==str(p).lstrip('/') or name.startswith(str(p).lstrip('/')+'/') for p in paths)


def inspect_payload(payload, identity, budget):
    with payload.open('rb') as source: manifest=verify_payload(source,identity,budget)
    with tarfile.open(payload) as outer:
        plan=manifest['plan']
        paths=validate_plan(plan,manifest)
        for kind in COMPONENTS:
            with outer.extractfile(kind) as content, tarfile.open(fileobj=content) as archive:
                for entry in archive:
                    require(allowed(entry.name.rstrip('/'),kind,paths),'unexpected component destination')
                monitoring.check_archive(archive, kind, plan, STATE)
    # Verify required recovery material and the copied databases in private
    # staging before any target replacement, even when hashes are self-consistent.
    with tempfile.TemporaryDirectory(prefix='validate-',dir=payload.parent) as temp:
        temp=Path(temp)
        with tarfile.open(payload) as outer:
            for kind,dbpath,local in (('k3s.tar',SERVER/'db/state.db','cluster.db'),
                                      ('volumes.tar',Path(plan['database']),'platform.db')):
                with outer.extractfile(kind) as content,tarfile.open(fileobj=content) as inner:
                    names=set(inner.getnames())
                    for suffix in ('','-wal','-shm'):
                        name=str(dbpath).lstrip('/')+suffix
                        if suffix=='':require(name in names,'database missing from backup')
                        if name in names:
                            with inner.extractfile(name) as source,(temp/(local+suffix)).open('wb') as out:
                                shutil.copyfileobj(source,out,1024*1024)
                    if kind=='k3s.tar':
                        token=str(SERVER/'token').lstrip('/')
                        require(token in names and 0<inner.getmember(token).size<=1024*1024,'server token missing or invalid')
                try:
                    with contextlib.closing(sqlite3.connect((temp/local).as_uri()+'?mode=ro',uri=True)) as db:
                        require(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok','backup database integrity failure')
                        if kind=='volumes.tar':
                            require(db.execute('SELECT count(*) FROM administrators').fetchone()[0]==1,'backup has no configured administrator')
                            require([r[0] for r in db.execute('SELECT name FROM schema_migrations ORDER BY name')]==plan['schemas'],'backup schema identity mismatch')
                            require(not db.execute("SELECT 1 FROM operations WHERE state NOT IN ('succeeded','failed') LIMIT 1").fetchone(),'backup contains unresolved operations')
                except sqlite3.Error:raise MaintenanceError('backup database structure is invalid') from None
            with outer.extractfile('host.tar') as content,tarfile.open(fileobj=content) as host:
                names=set(host.getnames())
                required=[STATE/'owner',STATE/'release.env']
                if 'etc/rancher/k3s' in HOST_PATHS:required.append(Path('/etc/rancher/k3s/config.yaml'))
                if plan['home']:
                    required += [STATE/'home.json',STATE/'network-agent.kubeconfig',STATE/'network-agent-owner']
                    if plan['home']['profile']=='home-https':required += [STATE/'pki/ca.key',STATE/'pki/ca.crt']
                else:required.append(STATE/'maintenance-identity.json')
                require(all(str(f).lstrip('/') in names for f in required),'host recovery material missing')
                raw=host.extractfile(str(STATE/'release.env').lstrip('/')).read(65537)
                require(len(raw)<=65536,'release identity too large')
                env=dict(line.split('=',1) for line in raw.decode().splitlines())
                require(env.get('PLATFORM_VERSION')==identity['platformVersion'] and env.get('PLATFORM_COMMIT')==identity['platformCommit'],'host release identity mismatch')
    return plan


def extract_payload(payload, plan, revoke_sessions=True):
    # Only called with verified payload, stopped writers and persistent startup
    # fence. No tarfile.extract/extractall or user-controlled target root exists.
    paths=[Path(v['path']) for v in plan['volumes'] if v['path']]
    with tarfile.open(payload) as outer:
        for kind in ('host.tar','k3s.tar','volumes.tar'):
            with outer.extractfile(kind) as content, tarfile.open(fileobj=content) as archive:
                directories=[]
                for entry in archive:
                    require(allowed(entry.name.rstrip('/'),kind,paths),'unexpected destination')
                    dest=Path('/')/entry.name
                    for parent in dest.parents:
                        require(not parent.is_symlink(),'symlink in restore target')
                    require(not dest.is_symlink(),'restore target is symlink')
                    if entry.isdir(): dest.mkdir(parents=True,exist_ok=True);directories.append((dest,entry));continue
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
                    with os.fdopen(fd,'wb') as target, archive.extractfile(entry) as source:
                        shutil.copyfileobj(source,target,1024*1024);os.fchown(target.fileno(),entry.uid,entry.gid)
                        os.fchmod(target.fileno(),entry.mode & 0o777);target.flush();os.fsync(target.fileno())
                    syncdir(dest.parent)
                for dest,entry in reversed(directories):
                    os.chown(dest,entry.uid,entry.gid);dest.chmod(entry.mode & 0o3777);syncdir(dest)
    with contextlib.closing(sqlite3.connect(plan['database'])) as db:
        require(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok','restored database integrity failure')
        if revoke_sessions:
            db.execute('DELETE FROM sessions')
            # Disaster restore must not reactivate credentials revoked after
            # backup. A fenced in-place upgrade recovery retains live identity.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='machine_tokens'").fetchone():
                db.execute("UPDATE machine_tokens SET revoked_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') "
                           "WHERE revoked_at IS NULL")
            db.commit()
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')


def input_payload(source, directory, max_bytes):
    path=Path(source);fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        st=os.fstat(fd);owner={0,int(os.environ.get('SUDO_UID',os.geteuid()))}
        require(stat.S_ISREG(st.st_mode) and st.st_uid in owner and not st.st_mode&0o077 and st.st_nlink==1,
                'decrypted payload must be a private regular file owned by root or the invoking administrator')
        require(0<st.st_size<=max_bytes,'payload outside size budget')
        require(shutil.disk_usage(directory).free > st.st_size*2+128*1024*1024,'insufficient staging space')
        with os.fdopen(os.dup(fd),'rb') as inp, (directory/'payload.tar').open('xb') as out:
            remaining=st.st_size
            while remaining:
                block=inp.read(min(remaining,1024*1024));require(block,'payload changed while copying')
                out.write(block);remaining-=len(block)
            require(not inp.read(1), 'payload grew while copying')
            out.flush();os.fsync(out.fileno())
    finally: os.close(fd)
    return directory/'payload.tar'


class Engine:
    def __init__(self, host, journal): self.host=host;self.journal=journal

    def finish(self):
        j=self.journal;plan=j.data['plan'];j.save(phase='resuming')
        if j.data.get('untouched'):self.host.resume_unmodified(plan)
        else:self.host.resume(plan)
        unfence(plan)
        work=j.data.get('work')
        if work:
            path=Path(work);require(path.parent==j.directory and path.name.startswith('staging-') and not path.is_symlink(),'unsafe staging journal')
            shutil.rmtree(path)
        j.save(phase='complete',completedAt=time.time())

    def backup(self, output, recipient):
        require(re.fullmatch(r'age1[0-9a-z]{58}',recipient), 'a native age X25519 public recipient is required')
        output=output.absolute();sidecar=Path(str(output)+'.sha256')
        require(not output.exists() and not output.is_symlink() and not sidecar.exists() and not sidecar.is_symlink(),'backup destination or checksum exists')
        parent=output.parent;require(parent.is_dir() and not parent.is_symlink() and not parent.stat().st_mode&0o077,'backup destination must be a private directory')
        plan=self.host.inventory()
        with contextlib.closing(sqlite3.connect(Path(plan['database']).as_uri()+'?mode=ro',uri=True)) as db:
            require(db.execute('SELECT count(*) FROM administrators').fetchone()[0]==1,'backup requires a configured administrator')
        paths=[Path('/')/n for n in HOST_PATHS if (Path('/')/n).exists()]+[SERVER]+[Path(v['path']) for v in plan['volumes'] if v['path']]
        check_space(paths,[self.journal.directory,parent])
        # Validate age/recipient before interrupting the installation.
        run(['/usr/bin/age','--encrypt','--recipient',recipient],input=b'preflight')
        self.journal.begin('backup',plan,untouched=True)
        directory=Path(tempfile.mkdtemp(prefix='staging-',dir=self.journal.directory));self.journal.save(work=str(directory))
        try:
            fence(plan,self.journal.data['id'])
            final=self.host.inventory()
            require(final['identity']==plan['identity'] and final['database']==plan['database'], 'installation changed while fencing')
            require(final.get('monitoring') == plan.get('monitoring'), 'monitoring changed while fencing')
            plan=final
            paths=[Path('/')/n for n in HOST_PATHS if (Path('/')/n).exists()]+[SERVER]+[Path(v['path']) for v in plan['volumes'] if v['path']]
            self.journal.save(phase='quiescing',plan=plan,untouched=False)
            self.host.quiesce(plan);plan['capturedAt']=time.time();self.journal.save(phase='copying',plan=plan)
            check_space(paths,[directory,parent])
            payload=pack(directory,plan);self.journal.save(phase='encrypting')
            encrypted=directory/'backup.age'
            run(['/usr/bin/age','--encrypt','--recipient',recipient,'--output',encrypted,payload],timeout=3600)
            with encrypted.open('rb') as stream:os.fsync(stream.fileno())
            # Hard link publication is exclusive; use a temporary file on the
            # destination filesystem before the no-overwrite atomic link.
            fd,temp=tempfile.mkstemp(prefix='.backup-',dir=parent)
            try:
                with os.fdopen(fd,'wb') as target,encrypted.open('rb') as source:
                    shutil.copyfileobj(source,target,1024*1024);target.flush();os.fsync(target.fileno())
                os.link(temp,output);syncdir(parent)
            finally:Path(temp).unlink(missing_ok=True)
            checksum=sha256(output)
            require(not Path(str(output)+'.sha256').exists(),'checksum destination already exists')
            publish_bytes(Path(str(output)+'.sha256'),(checksum+'  '+output.name+'\n').encode())
            uid=int(os.environ.get('SUDO_UID','0'));gid=int(os.environ.get('SUDO_GID','0'))
            os.chown(output,uid,gid);os.chown(str(output)+'.sha256',uid,gid)
            self.finish()
            return {'state':'complete','sha256':checksum,'bytes':output.stat().st_size,'installationID':plan['identity']['installationID']}
        except BaseException:
            # Backup never overwrites source state. Resume is safe and explicit
            # after SIGKILL; ordinary exceptions attempt the same recovery.
            try:self.finish()
            except BaseException:pass
            raise

    def fresh(self, target):
        with contextlib.closing(sqlite3.connect(Path(target['database']).as_uri()+'?mode=ro',uri=True)) as db:
            require(all(db.execute('SELECT count(*) FROM '+t).fetchone()[0]==0 for t in ('administrators','applications','secrets','registry_credentials')), 'restore target is no longer unused')

    def abort(self):
        j=self.journal
        require(j.data and j.data['kind']=='restore' and j.data['phase'] in ('fencing','quiescing'), 'only a restore before filesystem replacement can be aborted')
        j.save(kind='backup',plan=j.data['target'],untouched=False)
        self.finish()

    def restore(self, source, source_id, confirmation, max_bytes):
        require(not self.journal.data or self.journal.data['phase']=='complete','interrupted maintenance requires resume')
        target=self.host.inventory();identity={**target['identity'],'installationID':source_id}
        require(confirmation==target['identity']['installationID'],'target confirmation differs')
        with contextlib.closing(sqlite3.connect(Path(target['database']).as_uri()+'?mode=ro',uri=True)) as db:
            require(db.execute('SELECT count(*) FROM administrators').fetchone()[0]==0 and db.execute('SELECT count(*) FROM applications').fetchone()[0]==0,'restore requires an unused fresh same-release target')
        require(len(target['volumes'])==1,'fresh restore target has unexpected volumes')
        directory=Path(tempfile.mkdtemp(prefix='staging-',dir=self.journal.directory))
        try:
            payload=input_payload(source,directory,max_bytes)
            plan=inspect_payload(payload,identity,max_bytes)
            require(plan['schemas']==target['schemas'], 'schema identities differ')
            require(plan['agent']==target['agent'],'dedicated agent UID/GID differs')
            for key in ('address','interface','subnet','profile'):
                require((plan['home'] or {}).get(key)==(target['home'] or {}).get(key),'host network layout differs')
            monitoring.check_restore_destination(plan, STORAGE)
            self.journal.begin('restore',plan)
            self.journal.save(work=str(directory),target=target,payloadSHA256=sha256(payload))
            fence(target,self.journal.data['id']);self.fresh(target);self.journal.save(phase='quiescing')
            self.host.quiesce(target)
            monitoring.check_restore_destination(plan, STORAGE)
            self.journal.save(phase='restoring')
            self.restore_files()
        except BaseException:
            if not self.journal.data or self.journal.data['phase']=='complete':shutil.rmtree(directory)
            raise

    def restore_files(self):
        j=self.journal;require(j.data['kind']=='restore','not a restore journal')
        directory=Path(j.data['work']);require(directory.parent==j.directory and directory.name.startswith('staging-') and not directory.is_symlink(),'unsafe restore staging')
        payload=directory/'payload.tar';require(sha256(payload)==j.data['payloadSHA256'],'staged restore payload changed')
        plan=inspect_payload(payload,j.data['plan']['identity'],payload.stat().st_size)
        self.host.assert_stopped()
        # All deleted roots were inventoried on an unused target or came from
        # the verified backup; no unrelated filesystem root is permitted.
        roots=[STATE,SERVER]+[Path(v['path']) for v in j.data['target']['volumes'] if v['path']]+[Path(v['path']) for v in plan['volumes'] if v['path']]
        for path in set(roots):
            require(not path.is_symlink(),'restore root is symbolic link')
            if path.exists():shutil.rmtree(path)
        # Retain imported images but discard the fresh cluster's agent trust
        # credentials. K3s regenerates them against the restored CA/token.
        agent=SERVER.parent/'agent'
        if agent.exists():
            for path in agent.iterdir():
                if path.name in ('containerd','images'): continue
                if path.is_dir() and not path.is_symlink():shutil.rmtree(path)
                else:path.unlink()
        extract_payload(payload,plan)
        self.finish()

    def resume(self):
        j=self.journal;require(j.data and j.data['phase']!='complete','no interrupted maintenance')
        if j.data['kind']=='restore' and j.data['phase']!='resuming':
            if j.data['phase'] in ('fencing','quiescing'):
                self.fresh(j.data['target'])
                self.host.stop_all(j.data['target'])
                monitoring.check_restore_destination(j.data['plan'], STORAGE)
                j.save(phase='restoring')
            self.restore_files()
        else:self.finish()


def main():
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    for name in ('status','boot-check','resume','abort'):commands.add_parser(name)
    monitor=commands.add_parser('monitoring', help='manage the private monitoring profile')
    monitor.add_argument('action', choices=('enable', 'status', 'credentials', 'disable'))
    monitor.add_argument('--confirm-installation', help='required for removal of both monitoring stores')
    backup=commands.add_parser('backup');backup.add_argument('--output',type=Path,required=True);backup.add_argument('--recipient',required=True)
    for name in ('verify','restore'):
        cmd=commands.add_parser(name);cmd.add_argument('--payload',type=Path,required=True);cmd.add_argument('--source-installation',required=True)
        cmd.add_argument('--max-bytes',type=int,default=64*1024**3)
        if name=='restore':cmd.add_argument('--confirm-target',required=True)
    args=parser.parse_args()
    require(os.geteuid()==0 and sys.platform=='linux','maintenance requires root on Linux')
    os.umask(0o077)
    if args.command=='boot-check':require(boot_allowed(),'maintenance recovery must finish before startup');return
    j=Journal(WORK)
    try:
        require(not j.data or j.data['kind'] != 'upgrade' or j.data['phase'] == 'complete',
                'use platform-upgrade to finish the interrupted upgrade')
        host=Host();engine=Engine(host,j)
        if args.command=='status':
            try:identity=host.identity()
            except (OSError,ValueError,KeyError):identity=j.data['plan'].get('identity') if j.data else None
            print(json.dumps({'identity':identity,'maintenance':{k:j.data[k] for k in ('kind','phase','startedAt')} if j.data else None}));return
        if args.command=='monitoring':
            require(not j.data or j.data['phase']=='complete', 'finish interrupted maintenance first')
            from monitoring_setup import Profile
            profile = Profile(host)
            if args.action == 'disable':
                result = profile.disable(args.confirm_installation)
            else:
                require(args.confirm_installation is None, 'confirmation is only accepted for disable')
                result = getattr(profile, args.action)()
            print(json.dumps(result))
            return
        if args.command=='backup':result=engine.backup(args.output,args.recipient)
        elif args.command=='restore':engine.restore(args.payload,args.source_installation,args.confirm_target,args.max_bytes);result={'state':'complete','freshLoginRequired':True}
        elif args.command=='resume':engine.resume();result={'state':'complete'}
        elif args.command=='abort':engine.abort();result={'state':'complete'}
        else:
            with tempfile.TemporaryDirectory(prefix='staging-',dir=WORK) as d:
                payload=input_payload(args.payload,Path(d),args.max_bytes)
                plan=inspect_payload(payload,{**host.identity(),'installationID':args.source_installation},args.max_bytes)
                result={'state':'verified','identity':plan['identity'],'volumeCount':len(plan['volumes']), 'restorePerformed':False}
        print(json.dumps(result))
    finally:j.close()


if __name__=='__main__':
    sys.modules['maintenance'] = sys.modules[__name__]
    try:main()
    except (MaintenanceError,InvalidBackup,monitoring.InvalidProfile) as error:
        print('Maintenance refused: '+str(error)+'. Inspect status; resume interrupted work.',file=sys.stderr)
        sys.exit(1)
    except (OSError,ValueError,KeyError,subprocess.TimeoutExpired,sqlite3.Error,tarfile.TarError):
        # No raw stderr or exception values: backup paths/configuration are private.
        print('Maintenance failed; inspect platform-maintenance status and use resume for interrupted work.',file=sys.stderr)
        sys.exit(1)
