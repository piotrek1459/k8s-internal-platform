"""Explicit operator commands for the private monitoring profile.

The caller holds the maintenance journal lock. Create responses, never a scan
of existing resources, establish ownership. Failed provisioning leaves a
private partial inventory for explicit, guarded removal.
"""
import base64
import json
import os
from pathlib import Path
import secrets
import shutil
import stat
import time

import maintenance as m
import monitoring as profile
import monitoring_profile as spec

NS = profile.NAMESPACE


def capacity():
    available = int(next((line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines()
                          if line.startswith('MemAvailable:')), '0')) * 1024
    m.require(available >= 2 * 1024**3, 'monitoring requires at least 2 GiB available memory')
    m.require(shutil.disk_usage(m.STORAGE).free >= 8 * 1024**3,
              'monitoring requires at least 8 GiB available on local storage')


class Profile:
    def __init__(self, host):
        self.host = host
        self.kube = host.kube
        self.identity = host.identity()
        self.id = self.identity['installationID']
        self.receipt = m.STATE / profile.RECEIPT
        self.pending = m.STATE / profile.PENDING

    def submit(self, args, data):
        # No credentials on argv, no last-applied annotation and no raw errors.
        result = m.run([m.TOOLS/'kubectl', '--kubeconfig=/etc/rancher/k3s/k3s.yaml', *args],
                       input=json.dumps(data).encode(), timeout=120)
        return json.loads(result)

    def namespace(self):
        return self.kube('get', 'namespace', NS, '--ignore-not-found', '-o', 'json') or None

    def items(self, kind):
        return self.kube('-n', NS, 'get', kind, '-o', 'json')['items']

    def save(self, data):
        m.atomic(self.pending, json.dumps(data).encode())

    def read_pending(self):
        if not self.pending.exists() and not self.pending.is_symlink():
            return None
        info = self.pending.lstat()
        m.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1
                  and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= profile.MAX_RECEIPT,
                  'unsafe monitoring intent')
        work = json.loads(self.pending.read_bytes())
        m.require(work['installationID'] == self.id and work['phase'] in ('creating', 'removing'),
                  'monitoring intent belongs to a different installation')
        return work

    def status(self):
        work = self.read_pending()
        if work:
            return {'state': work['phase'], 'installationID': self.id}
        record = profile.read(m.STATE, self.identity)
        ns = self.namespace()
        if not record:
            m.require(ns is None, 'unowned monitoring namespace')
            return {'state': 'disabled', 'installationID': self.id}
        controllers = self.items('deployments')
        profile.verify(self.kube, record, ns, controllers, self.items('pvc'), m.STORAGE)
        ready = sorted(d['metadata']['name'] for d in controllers if d.get('status', {}).get('readyReplicas') == 1)
        return {'state': 'enabled', 'installationID': self.id, 'ready': ready,
                'healthy': ready == sorted(profile.WRITERS)}

    def credentials(self):
        m.require(self.status()['state'] == 'enabled', 'verified monitoring profile required')
        record = profile.read(m.STATE, self.identity)
        secret = self.kube('-n', NS, 'get', 'secret', 'grafana', '-o', 'json')
        m.require(profile.fingerprint(secret) == record['resources']['Secret/grafana'], 'Grafana credential changed')
        return {'username': 'admin', 'password': base64.b64decode(secret['data']['password'], validate=True).decode()}

    def enable(self):
        status = self.status()
        if status['state'] == 'enabled':
            return status
        m.require(status['state'] == 'disabled', 'unfinished monitoring change, inspect status before removal')
        self.host.inventory()
        capacity()
        work = {'installationID': self.id, 'phase': 'creating', 'namespaceUID': None,
                'resources': {}, 'deployments': {}, 'volumes': {}}
        self.save(work)
        for obj in spec.resources(self.id, 'kip_ob_'+secrets.token_hex(32), secrets.token_hex(24)):
            live = self.submit(['create', '-f', '-', '-o', 'json'], obj)
            kind, name = obj['kind'], obj['metadata']['name']
            m.require((live['kind'], live['metadata']['name']) == (kind, name), 'unexpected create response')
            profile.owned(live, work)
            uid = live['metadata']['uid']
            if kind == 'Namespace':
                work['namespaceUID'] = uid
            elif kind == 'PersistentVolumeClaim':
                work['volumes'][name] = {'uid': uid}
            elif kind == 'Deployment':
                work['deployments'][name] = profile.fingerprint(live)
            else:
                work['resources'][kind+'/'+name] = profile.fingerprint(live)
            self.save(work)
        self.wait_ready()
        claims = self.items('pvc')
        for claim in claims:
            name = claim['metadata']['name']
            volume = work['volumes'][name]
            m.require(claim['metadata']['uid'] == volume['uid'], 'monitoring claim changed during provisioning')
            pv = self.kube('get', 'pv', claim['spec']['volumeName'], '-o', 'json')
            volume['pvUID'] = pv['metadata']['uid']
        record = {k: v for k, v in work.items() if k != 'phase'}
        record['schemaVersion'] = 1
        profile.validate(record, self.identity)
        profile.verify(self.kube, record, self.namespace(), self.items('deployments'), claims, m.STORAGE)
        m.publish_bytes(self.receipt, json.dumps(record).encode())
        self.forget(self.pending)
        return self.status()

    def wait_ready(self):
        end = time.monotonic()+480
        while time.monotonic() < end:
            ready = {d['metadata']['name'] for d in self.items('deployments') if d.get('status', {}).get('readyReplicas') == 1}
            if ready == set(profile.WRITERS):
                return
            time.sleep(3)
        raise m.MaintenanceError('monitoring readiness timed out, inspect Pods and remove the incomplete profile')

    @staticmethod
    def forget(path):
        path.unlink()
        m.syncdir(path.parent)

    def check_removal(self, work):
        # Refuse foreign resources, including custom resources which are not
        # part of the controller checks performed for a normal backup.
        deployments = self.items('deployments')
        claims = self.items('pvc')
        for obj in deployments+claims:
            profile.owned(obj, work)
        m.require({d['metadata']['name']: profile.fingerprint(d) for d in deployments} == work['deployments']
                  and all(d['spec']['replicas'] == 1 for d in deployments), 'monitoring Deployments changed')
        m.require({c['metadata']['name']: c['metadata']['uid'] for c in claims}
                  == {name: v['uid'] for name, v in work['volumes'].items()}, 'monitoring claims changed')
        profile.check_children(self.kube, work, deployments, False)
        kinds = self.kube('api-resources', '--verbs=list', '--namespaced', '-o', 'name').decode().splitlines()
        controlled = {'deployments.apps', 'replicasets.apps', 'pods', 'persistentvolumeclaims',
                      'services', 'configmaps', 'secrets', 'serviceaccounts', 'networkpolicies.networking.k8s.io',
                      'roles.rbac.authorization.k8s.io', 'rolebindings.rbac.authorization.k8s.io',
                      'events', 'events.events.k8s.io', 'pods.metrics.k8s.io'}
        other = sorted(set(kinds) - controlled)
        for obj in self.items(','.join(other)):
            meta = obj['metadata']
            if obj['kind'] == 'Endpoints' and 'Service/'+meta['name'] in work['resources']:
                continue
            if obj['kind'] == 'EndpointSlice' and any(
                    ref['kind'] == 'Service' and ref['uid'] == work['resources'].get('Service/'+ref['name'], {}).get('uid')
                    for ref in meta.get('ownerReferences', [])):
                continue
            raise m.MaintenanceError('unrecognized namespace contents prevent monitoring removal')

    def disable(self, confirmation):
        m.require(confirmation == self.id, 'confirm the installation ID to erase monitoring data')
        work = self.read_pending()
        record = profile.read(m.STATE, self.identity)
        ns = self.namespace()
        if not work:
            if not record:
                m.require(ns is None, 'unowned monitoring namespace')
                return self.status()
            self.status()
            work = dict(record, phase='removing')
        if record:
            m.require(work['namespaceUID'] == record['namespaceUID'], 'monitoring intent and receipt disagree')
        if ns and ns['metadata'].get('deletionTimestamp'):
            m.require(work['phase'] == 'removing' and work['namespaceUID'] == ns['metadata']['uid'],
                      'unrecognized namespace deletion')
            self.kube('wait', '--for=delete', 'namespace/'+NS, '--timeout=120s')
            ns = self.namespace()
        if ns:
            profile.owned(ns, work)
            m.require(work['namespaceUID'] == ns['metadata']['uid'], 'monitoring namespace replaced')
            self.check_removal(work)
            work['phase'] = 'removing'
            self.save(work)
            self.submit(['delete', '--raw', '/api/v1/namespaces/'+NS, '-f', '-'],
                        {'kind': 'DeleteOptions', 'apiVersion': 'v1', 'preconditions': {'uid': work['namespaceUID']}})
            self.kube('wait', '--for=delete', 'namespace/'+NS, '--timeout=120s')
        else:
            m.require(work['phase'] == 'removing' or not work['namespaceUID'], 'monitoring namespace disappeared')
        m.require(self.namespace() is None, 'monitoring namespace still exists')
        if record:
            self.forget(self.receipt)
        self.forget(self.pending)
        return self.status()
