#!/usr/bin/env python3
"""Check real rendered gateway resources and maintenance ownership refusals."""
import base64
import copy
import json
from pathlib import Path
import subprocess
import sys
import uuid
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'installer'))
import maintenance as m

helm = sys.argv[1]
identity = {'installationID': '123456abcdef'}
command = [helm, 'template', 'platform', str(ROOT/'deploy/helm/platform'),
           '--namespace', 'platform-system', '--set', 'image.tag=dev']
def render(extra=()):
    return list(yaml.safe_load_all(subprocess.check_output(command+list(extra), text=True)))
assert not any(o['metadata']['name'].startswith('platform-public') for o in render())
options = ['--set', 'publicGateway.enabled=true', '--set-string', 'publicGateway.installationID='+identity['installationID']]
objects = [o for o in render(options) if o['metadata']['name'].startswith('platform-public')]
assert len(objects) == 9
held = [o for o in render(options + ['--set', 'upgradeHold=true']) if o['kind'] == 'Deployment']
assert {o['metadata']['name']: o['spec']['replicas'] for o in held} == {'platform': 1, 'platform-public': 0}
for o in objects:
    o['metadata']['uid'] = str(uuid.uuid4())
    o['metadata'].setdefault('annotations', {}).update({
        'meta.helm.sh/release-name': 'platform', 'meta.helm.sh/release-namespace': 'platform-system'})
deployment = next(o for o in objects if o['kind']=='Deployment')
for v in deployment['spec']['template']['spec']['volumes']:
    if 'configMap' in v:v['configMap'].setdefault('defaultMode', 420)
service = next(o for o in objects if o['kind']=='Service')
for p in service['spec']['ports']:p.setdefault('protocol', 'TCP')
objects.append({'kind': 'Secret', 'metadata': {'namespace': 'platform-system', 'name': 'platform-public-tls',
    'uid': str(uuid.uuid4()), 'labels': copy.deepcopy(deployment['metadata']['labels'])},
    'type': 'kubernetes.io/tls', 'data': {key: base64.b64encode(value).decode() for key,value in
        {'tls.crt': b'public certificate fixture', 'tls.key': b'private leaf fixture'}.items()}})
names = {'configmap':'ConfigMap', 'service':'Service', 'serviceaccount':'ServiceAccount',
         'role':'Role', 'rolebinding':'RoleBinding', 'clusterrole':'ClusterRole',
         'clusterrolebinding':'ClusterRoleBinding', 'ingressclass':'IngressClass', 'secret':'Secret'}
class Host(m.Host):
    def __init__(self, resources):self.resources=resources
    def kube(self, *args):
        namespace = args[1] if args[0]=='-n' else ''
        args = args[2:] if namespace else args
        _,kind,name,*_=args
        return next(o for o in self.resources if o['kind']==names[kind] and
                    o['metadata']['name']==name and o['metadata'].get('namespace','')==namespace)
def check(resources):
    d=next(o for o in resources if o['kind']=='Deployment')
    return Host(resources).public_gateway(d, identity)
descriptor=check(objects)
assert descriptor['resources']['deployment']==deployment['metadata']['uid']
assert descriptor['configuration']['stage']=='foundation'
assert json.loads(next(o for o in objects if o['kind']=='ConfigMap')['data']['dynamic.yaml']) == m.public_gateway_tls()
assert not any(o['kind']=='Role' and o['metadata']['namespace']=='platform-system' for o in objects)
assert all(not any(v in r['verbs'] for v in ('create','update','patch','delete','*'))
           for o in objects if o['kind'] in ('Role','ClusterRole') for r in o['rules'])

def mutate(kind, change):
    resources=copy.deepcopy(objects);obj=next(o for o in resources if o['kind']==kind)
    change(obj)
    try:check(resources)
    except m.MaintenanceError:return
    raise AssertionError('Maintenance accepted changed '+kind)
mutate('Deployment', lambda o:o['metadata']['labels'].update({'platform.local/installation-id':'fedcba654321'}))
mutate('Deployment', lambda o:o['spec']['template']['spec'].update({'hostNetwork':True}))
mutate('Deployment', lambda o:o['spec']['template']['spec']['containers'][0]['args'].append('--api.insecure=true'))
mutate('Deployment', lambda o:o['spec']['template']['spec']['containers'][0]['securityContext'].update({'privileged':True}))
for override in ({'runAsUser':0}, {'runAsNonRoot':False}, {'procMount':'Unmasked'}):
    mutate('Deployment', lambda o:o['spec']['template']['spec']['containers'][0]['securityContext'].update(override))
mutate('Deployment', lambda o:o['spec']['template']['spec']['securityContext'].update({'supplementalGroups':[0]}))
mutate('Deployment', lambda o:o['spec']['template']['spec']['volumes'].append({'name':'host','hostPath':{'path':'/'}}))
mutate('Service', lambda o:o['spec'].update({'type':'NodePort'}))
mutate('Service', lambda o:o['spec'].update({'externalIPs':['192.0.2.1']}))
mutate('Role', lambda o:o['rules'][0]['verbs'].append('create'))
mutate('ClusterRoleBinding', lambda o:o['roleRef'].update({'name':'cluster-admin'}))
mutate('ConfigMap', lambda o:o['data'].update({'dynamic.yaml':json.dumps({'http':{'routers':{'management':{}}}})}))
mutate('Secret', lambda o:o['metadata']['labels'].update({'app.kubernetes.io/component':'private'}))
mutate('IngressClass', lambda o:o['metadata']['annotations'].update({'ingressclass.kubernetes.io/is-default-class':'true'}))

for extra in [ ['--set-string','publicGateway.installationID='],
               ['--set-string','publicGateway.image=docker.io/library/traefik:latest'],
               ['--set-string','publicGateway.tlsSecretName=platform-private-tls'],
               ['--set','publicGateway.hostNetwork=true'] ]:
    p=subprocess.run(command+options+extra,capture_output=True)
    assert p.returncode,'Unsafe/unsupported gateway chart option accepted: '+repr(extra)
print('Optional public gateway renders safely; actual maintenance validator rejects ownership, routing, exposure and privilege drift.')
