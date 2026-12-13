"""M6 A: actual isolated gateways; no internet publication or app API capability."""
import base64
import http.client
import importlib.util
import json
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time

from support import ROOT, free_ports


def verify_public_gateway(case):
    e=case.e
    if not e.owns_cluster:raise RuntimeError('Gateway fixtures require the owned disposable cluster')
    helm=[str(ROOT/'.local/bin/helm'),'--kubeconfig',str(e.config),'--kube-context','k3d-'+e.name]
    original=json.loads(e.run(*helm,'get','values','platform','-n','platform-system','-o','json',private=True).stdout)
    before_session=e.client.get('/auth/me')
    before_claim=json.loads(e.kubectl('-n','platform-system','get','pvc','platform-metadata','-o','json').stdout)['metadata']['uid']
    case.assertFalse(original.get('publicGateway',{}).get('enabled',False))
    case.assertEqual(e.kubectl('-n','platform-system','get','deployment','platform-public',check=False).returncode,1)
    node=json.loads(e.run('docker','inspect','k3d-'+e.name+'-server-0',private=True).stdout)[0]
    network=node['NetworkSettings']['Networks']['k3d-'+e.name]
    balancer=json.loads(e.run('docker','inspect','k3d-'+e.name+'-serverlb',private=True).stdout)[0]
    balancer_address=balancer['NetworkSettings']['Networks']['k3d-'+e.name]['IPAddress']
    private_port=int(e.env['PLATFORM_LAN_TEST_PORT']);public_port=free_ports(1)[0]
    installation=secrets.token_hex(6);apps=[];created=[];forwards=[];changed=False
    public_host='app.public.test';private_host='private.apps.home.arpa'
    names=[public_host,'class.public.test','namespace.public.test','label.public.test','external.public.test','barrier.public.test']

    with tempfile.TemporaryDirectory(prefix='platform-public-') as temporary:
        folder=Path(temporary)
        def create(obj):
            path=folder/'resource.json';path.write_text(json.dumps(obj));path.chmod(0o600)
            result=json.loads(e.kubectl('create','-f',path,'-o','json').stdout)
            created.append((result['kind'],result['metadata'].get('namespace',''),result['metadata']['name'],result['metadata']['uid']))
            return result

        def certificate(prefix,hosts,secret_name,public=False):
            directory=folder/prefix;directory.mkdir(mode=0o700)
            e.run('openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','2','-subj','/CN=Owned '+prefix+' CA',
                  '-keyout',directory/'ca.key','-out',directory/'ca.crt','-addext','basicConstraints=critical,CA:TRUE',private=True)
            e.run('openssl','req','-newkey','rsa:2048','-nodes','-subj','/CN='+hosts[0],
                  '-keyout',directory/'tls.key','-out',directory/'tls.csr',private=True)
            (directory/'extensions').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName='+','.join('DNS:'+name for name in hosts)+'\n')
            e.run('openssl','x509','-req','-in',directory/'tls.csr','-CA',directory/'ca.crt','-CAkey',directory/'ca.key',
                  '-CAcreateserial','-out',directory/'tls.crt','-days','2','-extfile',directory/'extensions',private=True)
            labels={'platform.local/e2e-owner':e.name}
            if public:labels.update({'app.kubernetes.io/part-of':'k8s-internal-platform',
                'app.kubernetes.io/component':'public-gateway','platform.local/installation-id':installation})
            create({'apiVersion':'v1','kind':'Secret','metadata':{'name':secret_name,'namespace':'platform-system','labels':labels},
                    'type':'kubernetes.io/tls','data':{key:base64.b64encode((directory/key).read_bytes()).decode() for key in ('tls.crt','tls.key')}})
            return directory

        def configure(values,reset=False):
            path=folder/'values.json';path.write_text(json.dumps(values));path.chmod(0o600)
            e.management.__exit__(None,None,None)
            e.run(*helm,'upgrade','platform',ROOT/'deploy/helm/platform','-n','platform-system',
                  '--reset-values' if reset else '--reuse-values','--values',path,
                  '--atomic','--cleanup-on-fail','--wait','--timeout','180s',private=True,timeout=420)
            e.start_management()

        def forward():
            log=(e.artifacts/'public-gateway-forward.log').open('a')
            process=subprocess.Popen(['kubectl','--kubeconfig',str(e.config),'--context','k3d-'+e.name,
                '-n','platform-system','port-forward','--address','127.0.0.1,::1','service/platform-public',str(public_port)+':443'],
                stdout=log,stderr=log,start_new_session=True)
            log.close();e.forwards.append(process);forwards.append(process)
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                if process.poll() is not None:raise AssertionError('Owned public gateway forward exited')
                try:
                    with socket.create_connection(('127.0.0.1',public_port),timeout=.5):return process
                except OSError:time.sleep(.2)
            raise AssertionError('Owned public gateway forward did not bind')

        def get(host,private=False,address='127.0.0.1',sni=None,headers=None,path='/version',verify=True,trust=None):
            directory=trust or (private_ca if private else public_ca)
            context=ssl.create_default_context(cafile=str(directory/'ca.crt')) if verify else ssl._create_unverified_context()
            port=private_port if private else public_port
            class Connection(http.client.HTTPSConnection):
                def connect(self):
                    self.sock=context.wrap_socket(socket.create_connection((address,port),timeout=3),server_hostname=sni or host)
            conn=Connection(host,port,timeout=3,context=context)
            try:
                conn.request('GET',path,headers={'Host':host,**(headers or {})})
                response=conn.getresponse();body=response.read(1024*1024)
                return response.status,body
            finally:conn.close()

        def wait(host,status=200,version=None,**kwargs):
            deadline=time.monotonic()+90;last=None
            while time.monotonic()<deadline:
                try:
                    code,body=get(host,**kwargs);last=code
                    if code==status and (version is None or json.loads(body)['version']==version):return
                except (OSError,ValueError):pass
                time.sleep(.5)
            raise AssertionError('Gateway response for '+host+' did not converge; last HTTP status '+str(last))

        def ingress(name,host,backend,namespace='platform-apps',klass='platform-public',visible=True):
            labels={'app.kubernetes.io/part-of':'k8s-internal-platform','platform.local/e2e-owner':e.name}
            if visible:labels['platform.local/visibility']='public'
            return create({'apiVersion':'networking.k8s.io/v1','kind':'Ingress','metadata':{
                'name':name,'namespace':namespace,'labels':labels,'annotations':{
                    'traefik.ingress.kubernetes.io/router.entrypoints':'public',
                    'traefik.ingress.kubernetes.io/router.tls':'true'}},
                'spec':{'ingressClassName':klass,'rules':[{'host':host,'http':{'paths':[{'path':'/','pathType':'Prefix',
                    'backend':{'service':{'name':backend,'port':{'number':80}}}}]}}]}})

        try:
            private_ca=certificate('private',['platform.home.arpa',private_host],'platform-private-public-e2e')
            public_ca=certificate('public',names,'platform-public-tls',public=True)
            changed=True
            configure({'privateLAN':{'enabled':True,'address':network['IPAddress'],'httpsPort':private_port,
                'allowedCIDRs':[network['Gateway']+'/32',network['IPAddress']+'/32',balancer_address+'/32','10.42.0.0/16'],
                'managementHostname':'platform.home.arpa','applicationDomain':'apps.home.arpa','tlsSecretName':'platform-private-public-e2e'},
                'publicGateway':{'enabled':True,'installationID':installation}})
            process=forward()
            case.assertEqual(e.client.get('/auth/me'),before_session)
            case.assertEqual(json.loads(e.kubectl('-n','platform-system','get','pvc','platform-metadata','-o','json').stdout)['metadata']['uid'],before_claim)
            private_app=e.create('private-gateway',exposure={'mode':'lan','hostname':private_host});apps.append(private_app)
            app=e.create('public-gateway');apps.append(app);service='app-'+app.replace('_','-')
            private_service='app-'+private_app.replace('_','-')
            public_route=ingress('m6-public-route',public_host,service)
            wait(public_host,version='v1');wait(private_host,private=True,version='v1')
            wait(public_host,address='::1',version='v1')
            with case.assertRaises(ssl.SSLError):get(public_host,trust=private_ca)
            for name in ('unknown.public.test','platform.home.arpa',private_host):
                with case.assertRaises(ssl.SSLError):get(name,verify=False)
            with case.assertRaises(ssl.SSLError):get(public_host,private=True,verify=False)
            for name in ('platform.home.arpa',private_host):
                for headers in ({},{'X-Forwarded-Host':public_host,'X-Forwarded-For':'127.0.0.1','X-Real-IP':'127.0.0.1','Forwarded':'host='+public_host+';proto=https'}):
                    case.assertIn(get(name,sni=public_host,headers=headers)[0],(404,421))
                    case.assertIn(get(name,sni=public_host,headers=headers,address='::1')[0],(404,421))
            for path in ('/api/v1/auth/me','/api/v1/setup/status','/setup','/dashboard/','/api/rawdata','/ping'):
                case.assertEqual(get(public_host,path=path)[0],404)

            ingress('m6-wrong-class','class.public.test',private_service,klass='platform-private')
            ingress('m6-wrong-namespace','namespace.public.test','platform',namespace='platform-system')
            ingress('m6-unlabelled','label.public.test',private_service,visible=False)
            create({'apiVersion':'v1','kind':'Service','metadata':{'name':'m6-external','namespace':'platform-apps',
                'labels':{'platform.local/e2e-owner':e.name}},'spec':{'type':'ExternalName',
                'externalName':'platform.platform-system.svc.cluster.local','ports':[{'port':80}]}})
            ingress('m6-external','external.public.test','m6-external')
            ingress('m6-barrier','barrier.public.test',service)
            wait('barrier.public.test',version='v1')
            for _ in range(3):
                for host in names[1:5]:case.assertEqual(get(host)[0],404)
                case.assertEqual(get(public_host)[0],200)
                time.sleep(1)

            actor='system:serviceaccount:platform-system:platform-public'
            for verb,resource,namespace,allowed in [('get','secrets','platform-apps',True),
                    ('get','secrets','platform-system',False),('get','deployments','platform-system',False),
                    ('create','secrets','platform-apps',False),('patch','ingresses','platform-apps',False)]:
                answer=e.kubectl('auth','can-i',verb,resource,'-n',namespace,'--as='+actor,check=False).stdout.strip()
                case.assertEqual(answer,'yes' if allowed else 'no')

            module_name='_public_gateway_maintenance_e2e'
            spec=importlib.util.spec_from_file_location(module_name,ROOT/'installer/maintenance.py')
            # Maintenance uses only the standard library and its sibling verifier.
            sys.path.insert(0,str(ROOT/'installer'))
            try:
                maintenance=importlib.util.module_from_spec(spec);spec.loader.exec_module(maintenance)
                class Host(maintenance.Host):
                    def kube(self,*args):return json.loads(e.kubectl(*args).stdout)
                deployment=json.loads(e.kubectl('-n','platform-system','get','deployment','platform-public','-o','json').stdout)
                descriptor=Host().public_gateway(deployment,{'installationID':installation})
                case.assertEqual(descriptor['resources']['deployment'],deployment['metadata']['uid'])
            finally:sys.path.pop(0)
            case.assertFalse(deployment['spec']['template']['spec'].get('hostNetwork',False))
            gateway_service=json.loads(e.kubectl('-n','platform-system','get','service','platform-public','-o','json').stdout)
            case.assertEqual(gateway_service['spec']['type'],'ClusterIP')
            case.assertFalse(gateway_service['spec'].get('externalIPs'))

            code,body=e.client.request('POST','/apps',{'name':'public-still-disabled','image':e.image('v1'),
                'profile':'http','containerPort':8080,'exposure':{'mode':'public','hostname':public_host}},
                {'Idempotency-Key':secrets.token_hex(16)})
            case.assertEqual(code,422);case.assertEqual(body['error']['code'],'UNSUPPORTED_SPEC')
            current=e.client.get('/apps/'+app)
            e.client.mutate('PATCH','/apps/'+app,{'version':current['version'],'image':e.image('v2')})
            wait(public_host,version='v2');wait(private_host,private=True,version='v1')
            e.stop_forward(process)
            e.kubectl('-n','platform-system','rollout','restart','deployment/platform-public')
            e.kubectl('-n','platform-system','rollout','status','deployment/platform-public','--timeout=180s')
            process=forward();wait(public_host,version='v2');wait(private_host,private=True,version='v1')
            # A missing leaf must leave no ready public backends while the
            # independently configured private gateway continues serving TLS.
            e.stop_forward(process)
            old=json.loads(e.kubectl('-n','platform-system','get','pods',
                '-l','app.kubernetes.io/name=platform-public','-o','json').stdout)['items']
            patch=[{'op':'replace','path':'/spec/template/spec/volumes/1/secret/secretName','value':'m6-missing-public-tls'}]
            e.kubectl('-n','platform-system','patch','deployment','platform-public','--type=json','-p',json.dumps(patch))
            for pod in old:
                e.kubectl('-n','platform-system','wait','--for=delete','pod/'+pod['metadata']['name'],'--timeout=120s')
            deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                endpoints=json.loads(e.kubectl('-n','platform-system','get','endpointslices',
                    '-l','kubernetes.io/service-name=platform-public','-o','json').stdout)['items']
                if not any(point.get('conditions',{}).get('ready') for item in endpoints for point in (item.get('endpoints') or [])):break
                time.sleep(.5)
            else:raise AssertionError('Missing public TLS retained a ready public backend')
            pending=json.loads(e.kubectl('-n','platform-system','get','pods',
                '-l','app.kubernetes.io/name=platform-public','-o','json').stdout)['items']
            case.assertTrue(pending)
            case.assertTrue(all(any(v.get('secret',{}).get('secretName')=='m6-missing-public-tls'
                for v in pod['spec']['volumes']) for pod in pending))
            wait(private_host,private=True,version='v1')
            patch[0]['value']='platform-public-tls'
            e.kubectl('-n','platform-system','patch','deployment','platform-public','--type=json','-p',json.dumps(patch))
            e.kubectl('-n','platform-system','rollout','status','deployment/platform-public','--timeout=180s')
            process=forward();wait(public_host,version='v2');wait(private_host,private=True,version='v1')
            live=json.loads(e.kubectl('-n','platform-apps','get','ingress',public_route['metadata']['name'],'-o','json').stdout)
            case.assertEqual(live['metadata']['uid'],public_route['metadata']['uid'])
            e.kubectl('-n','platform-apps','delete','ingress',live['metadata']['name'],'--wait=true')
            wait(public_host,status=404);wait(private_host,private=True,version='v1')
            e.record('Public gateway foundation: independent CA-verified TLS, private/unknown Host/SNI and forwarding-header refusal, class/namespace/label/ExternalName isolation, real RBAC and maintenance inventory, Service update/gateway restart/route withdrawal; app publication remains unsupported',
                checks={'passed':True,'clusterIPOnly':True,'publicAPIStillUnsupported':True,'privateRouteRetained':True,
                    'metadataClaimRetained':True,'originalSessionRetained':True,'maintenanceOwnedResourcesVerified':True,
                    'appNamespaceSecretReadScopeConfirmed':True,'managementSecretAccessRefused':True,
                    'publicGatewayRestartRecovered':True,'missingTLSNoReadyBackends':True,'removedRouteRefused':True,
                    'IPv6Scope':'actual IPv6 client over owned loopback port-forward; not native IPv6 internet ingress',
                    'publicInternetAcceptance':False})
        finally:
            for process in forwards:e.stop_forward(process)
            # Delete only recorded low-level fixtures before ordinary app cleanup.
            for kind,namespace,name,uid in reversed(created):
                args=['-n',namespace] if namespace else []
                found=e.kubectl(*args,'get',kind,name,'-o','json',check=False)
                if found.returncode:
                    case.assertIn('NotFound',found.stderr);continue
                case.assertEqual(json.loads(found.stdout)['metadata']['uid'],uid)
                e.kubectl(*args,'delete',kind,name,'--wait=true','--timeout=60s')
            if changed:configure(original,reset=True)
            for app in apps:e.delete(app)
            case.assertEqual(e.client.get('/auth/me'),before_session)
            case.assertEqual(e.kubectl('-n','platform-system','get','deployment','platform-public',check=False).returncode,1)
