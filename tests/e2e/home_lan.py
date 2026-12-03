"""Home profiles on a real gateway, Avahi link and ordinary browser trust store.

Containers model a LAN and host process boundary; physical multicast, Mac trust
UI and systemd/reboot remain native acceptance gates.
"""
import base64
import contextlib
import importlib.util
import hashlib
import ssl
import json
from pathlib import Path
import secrets
import shutil
import tempfile
import time

from support import ROOT


def verify_home_lan(case, profile):
    e=case.e
    module=importlib.util.spec_from_file_location('home_network',ROOT/'installer/home.py')
    home=importlib.util.module_from_spec(module);module.loader.exec_module(home)
    node_name='k3d-'+e.name+'-server-0';network_name='k3d-'+e.name
    node=json.loads(e.run('docker','inspect',node_name,private=True).stdout)[0]
    address=node['NetworkSettings']['Networks'][network_name]['IPAddress']
    bridge=json.loads(e.run('docker','network','inspect',network_name,private=True).stdout)[0]
    subnet=next(v['Subnet'] for v in bridge['IPAM']['Config'] if ':' not in v['Subnet'])
    image=e.name+'-home-client'
    if image not in e.fixture_image_tags:
        e.run('docker','build','-t',image,ROOT/'tests/e2e/fixtures/home-client',timeout=900)
        e.fixture_image_tags.append(image)
    agent=e.name+'-home-agent';client=e.name+'-home-browser'
    configured=False
    fresh_pvc=e.name+'-'+profile+'-metadata'
    baseline_identity=e.client.get('/auth/me')['administratorId']
    baseline_apps={a['id'] for a in e.client.get('/apps')['items']}
    baseline_pvc=json.loads(e.kubectl('-n','platform-system','get','pvc','platform-metadata','-o','json').stdout)['metadata']['uid']
    with tempfile.TemporaryDirectory(prefix='platform-home-e2e-') as directory:
        folder=Path(directory);state=folder/'state';state.mkdir()
        original=json.loads(e.run(ROOT/'.local/bin/helm','--kubeconfig',e.config,'get','values','platform','-n','platform-system','-o','json',private=True).stdout)
        (folder/'original.json').write_text(json.dumps(original))
        identity=secrets.token_hex(6)
        c={'schemaVersion':1,'profile':profile,'installationID':identity,'interface':'eth0','address':address,'subnet':subnet,
           'port':8080 if profile=='home-http' else 8443,'managementHostname':address if profile=='home-http' else 'platform-kip-'+identity+'.local',
           'applicationDomain':'kip-'+identity+'.local','managementCIDRs':[subnet],'applicationCIDRs':[subnet]}
        home.validate(c)
        kube=home.Kube(shutil.which('kubectl'),str(e.config))
        # Owned fixture cleanup precedes the second fresh profile; no production
        # installer migration support is inferred from this source-only harness.
        try:
            home.prepare(c,state,kube)
            setup=json.loads((state/'setup.json').read_text());e.secret_values.append(setup['token'])
            value=home.values(c,state,kube);value['privateLAN']={'enabled':False}
            (folder/'values.json').write_text(json.dumps(value))
            e.management.__exit__(None,None,None)
            configured=True
            e.run(ROOT/'.local/bin/helm','--kubeconfig',e.config,'upgrade','platform',ROOT/'deploy/helm/platform','-n','platform-system','--reuse-values','--values',folder/'values.json','--atomic','--wait','--timeout','180s',timeout=420)
            # Exercise protected first setup with fresh metadata. The baseline
            # PVC remains untouched; this is an external fixture, not a product
            # reset switch or an installer migration path.
            kube.apply({'apiVersion':'v1','kind':'PersistentVolumeClaim','metadata':{'name':fresh_pvc,'namespace':'platform-system','labels':{'platform.local/e2e-run':e.name}},
                'spec':{'accessModes':['ReadWriteOnce'],'resources':{'requests':{'storage':'256Mi'}}}})
            e.kubectl('-n','platform-system','patch','deployment','platform','--type=strategic','-p',json.dumps({'spec':{'template':{'spec':{'volumes':[{'name':'metadata','persistentVolumeClaim':{'claimName':fresh_pvc}}]}}}}))
            e.kubectl('-n','platform-system','rollout','status','deployment/platform','--timeout=180s')
            token=None
            for _ in range(60):
                obj=kube.get('secret','platform-home-agent-token');home.owned(obj,c)
                token=obj.get('data',{}).get('token')
                if token:break
                time.sleep(1)
            case.assertIsNotNone(token,'Scoped service-account credential not issued')
            admin=json.loads(e.kubectl('config','view','--raw','--minify','-o','json').stdout)
            cluster=admin['clusters'][0]['cluster'];cluster['server']='https://127.0.0.1:6443'
            scoped={'clusters':[{'cluster':cluster}],'users':[{'user':{'token':base64.b64decode(token).decode()}}]}
            e.secret_values.append(scoped['users'][0]['user']['token'])
            (state/'agent.json').write_text(json.dumps(scoped));(state/'agent.json').chmod(0o600)
            # This starts actual DBus/Avahi and the reviewed Python agent, not a
            # DNS stub, host-resolver override, broad API token or TLS bypass.
            e.run('docker','run','-d','--name',agent,'--network','container:'+node_name,'--tmpfs','/run:rw,nosuid,nodev',
                '-v',str(state)+':/state:ro','-v',str(ROOT/'installer/home.py')+':/home.py:ro',image,
                'bash','-ec','mkdir -p /run/dbus /run/kip-network /run/kip-state/pki; dbus-daemon --system --fork; avahi-daemon --daemonize --no-chroot; '
                'cp /state/home.json /state/agent.json /run/kip-state/; if [ -d /state/pki ]; then cp /state/pki/ca.key /state/pki/ca.crt /run/kip-state/pki/; fi; '
                'chown -R root:65534 /run/kip-state; chmod 0750 /run/kip-state /run/kip-state/pki; chmod 0640 /run/kip-state/*.json; '
                'if [ -f /run/kip-state/pki/ca.key ]; then chmod 0640 /run/kip-state/pki/ca.*; fi; '
                'chown 65534:65534 /run/kip-network; chmod 0700 /run/kip-network; '
                'exec setpriv --no-new-privs --reuid=65534 --regid=65534 --clear-groups --bounding-set=-all /usr/bin/python3 /home.py agent --state /run/kip-state --kubeconfig /run/kip-state/agent.json --runtime /run/kip-network',private=True)
            deadline=time.monotonic()+180
            while True:
                status=json.loads(kube.get('configmap','platform-home-status')['data']['status.json'])
                if status.get('state')=='ready':break
                if time.monotonic()>deadline:raise AssertionError('Host integration failed to become ready: '+json.dumps(status))
                time.sleep(2)
            # Least privilege is tested against the actual API server.
            account='system:serviceaccount:platform-system:platform-home-agent'
            for verb,resource,namespace in (('get','secrets','platform-apps'),('update','deployments','platform-system'),('create','secrets','platform-system')):
                result=e.kubectl('auth','can-i',verb,resource,'-n',namespace,'--as',account,check=False)
                case.assertEqual(result.stdout.strip(),'no')
            url=('http' if profile=='home-http' else 'https')+'://'+c['managementHostname']+':'+str(c['port'])
            cfg={'profile':profile,'url':url,'host':c['managementHostname'],'address':address,'password':e.password,'setupCode':setup['token'],'image1':e.image('v1'),'image2':e.image('v2'),'name':'home-'+secrets.token_hex(3)}
            (folder/'client.json').write_text(json.dumps(cfg));(folder/'client.json').chmod(0o600)
            e.run('docker','run','-d','--name',client,'--network',network_name,'--hostname','owned-home-browser',
                '-v',str(folder)+':/fixture','-v',str(ROOT/'tests/e2e/fixtures/home-client')+':/scripts:ro',image,private=True)
            client_ip=json.loads(e.run('docker','inspect',client,private=True).stdout)[0]['NetworkSettings']['Networks'][network_name]['IPAddress']
            cfg['clientAddress']=client_ip
            (folder/'client.json').write_text(json.dumps(cfg))
            e.run('docker','exec',client,'bash','-ec','mkdir -p /run/dbus; dbus-daemon --system --fork; avahi-daemon --daemonize --no-chroot',private=True)
            if profile=='home-https':
                # Trust only the owned CA, inside this disposable OS/NSS store.
                e.run('docker','exec',client,'bash','-ec','cp /fixture/state/pki/ca.crt /usr/local/share/ca-certificates/platform-test.crt; update-ca-certificates >/dev/null; mkdir -p /root/.pki/nssdb; certutil -N --empty-password -d sql:/root/.pki/nssdb; certutil -A -d sql:/root/.pki/nssdb -n platform-owned-test -t C,, -i /fixture/state/pki/ca.crt',private=True)
            browser_env=['-e','NODE_EXTRA_CA_CERTS=/usr/local/share/ca-certificates/platform-test.crt'] if profile=='home-https' else []
            with e.progress('Home '+profile+' browser lifecycle and independent access policies',900,True):
                e.run('docker','exec',*browser_env,client,'python','/scripts/browser.py',private=True,timeout=900)
            result=json.loads((folder/'result.json').read_text())
            deadline=time.monotonic()+90
            while True:
                status=json.loads(kube.get('configmap','platform-home-status')['data']['status.json'])
                if result['host'] not in status.get('names',{}):break
                case.assertLess(time.monotonic(),deadline,'Deleted application remained in discovery');time.sleep(2)
            case.assertEqual(e.resource('ingress',result['app']),[])
            # A separate retained workload isolates host-agent changes from app
            # lifecycle mutations. No application restart is allowed here.
            conflict_host='app-'+cfg['name']+'-probe-'+c['applicationDomain']
            e.run('docker','exec','-d',client,'/usr/bin/python3','/scripts/conflict.py',conflict_host,client_ip,private=True)
            deadline=time.monotonic()+15
            while not (folder/'conflict-ready.json').exists():
                case.assertLess(time.monotonic(),deadline,'Conflict fixture did not publish');time.sleep(.2)
            e.run('docker','exec',client,'python','/scripts/probe.py','create-conflict',private=True,timeout=400)
            e.run('docker','exec',client,'/usr/bin/python3','/scripts/conflict.py','stop',private=True)
            e.run('docker','exec',client,'python','/scripts/probe.py','ready',private=True,timeout=240)
            probe=json.loads((folder/'probe.json').read_text())
            before={p['metadata']['uid'] for p in e.resource('pods',probe['id'])}
            ca=(state/'pki/ca.crt').read_bytes() if profile=='home-https' else None
            if profile=='home-https':
                leaf=kube.get('secret','platform-private-tls');home.owned(leaf,c)
                original_leaf=base64.b64decode(leaf['data']['tls.crt'])
                for name in ('tls.crt','tls.key'):(folder/name).write_bytes(base64.b64decode(leaf['data'][name]))
                e.run('openssl','x509','-x509toreq','-in',folder/'tls.crt','-signkey',folder/'tls.key','-out',folder/'renew.csr',private=True)
                host=probe['url'].split('//',1)[1].split(':',1)[0]
                (folder/'renew.ext').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:'+c['managementHostname']+',DNS:'+host+',IP:'+address+'\n')
                e.run('openssl','x509','-req','-in',folder/'renew.csr','-CA',state/'pki/ca.crt','-CAkey',state/'pki/ca.key','-set_serial',str(secrets.randbits(128)+1),'-days','1','-sha256','-extfile',folder/'renew.ext','-out',folder/'near-expiry.crt',private=True)
                forced=(folder/'near-expiry.crt').read_bytes()
                leaf['data']['tls.crt']=base64.b64encode(forced).decode();kube.replace(leaf)
                deadline=time.monotonic()+180
                while True:
                    current=kube.get('secret','platform-private-tls')
                    status=json.loads(kube.get('configmap','platform-home-status')['data']['status.json'])
                    cert=base64.b64decode(current['data']['tls.crt'])
                    if cert not in (original_leaf,forced) and status.get('state')=='ready' and status.get('certificate',{}).get('fingerprint')==hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.decode())).hexdigest():break
                    case.assertLess(time.monotonic(),deadline,'Automatic leaf renewal did not reach the live gateway');time.sleep(2)
                case.assertEqual((state/'pki/ca.crt').read_bytes(),ca,'Renewal changed client trust')
                observed=json.loads(e.run('docker','exec',client,'python','/scripts/probe.py','check',private=True).stdout)
                case.assertEqual(observed['peerFingerprint'],status['certificate']['fingerprint'])
            # Restarting the process/Avahi fixture must republish the same name,
            # retain policy/CA identity and leave the actual application running.
            previous_status=json.loads(kube.get('configmap','platform-home-status')['data']['status.json'])
            e.run('docker','restart',agent,private=True)
            deadline=time.monotonic()+180
            while True:
                status=json.loads(kube.get('configmap','platform-home-status')['data']['status.json'])
                if status.get('observedAt')!=previous_status.get('observedAt') and status.get('state')=='ready':break
                case.assertLess(time.monotonic(),deadline,'Agent restart did not recover discovery');time.sleep(2)
            e.run('docker','exec',client,'python','/scripts/probe.py','check',private=True)
            case.assertEqual({p['metadata']['uid'] for p in e.resource('pods',probe['id'])},before,'Host reconciliation replaced application Pods')
            e.run('docker','exec',client,'python','/scripts/probe.py','delete',private=True,timeout=400)
            case.assertEqual(e.resource('deployments,services,ingresses',probe['id']),[])
            result['checks'] += ['fresh installer-code browser setup and replay refusal','owned name conflict and recovery without reallocation','agent restart without app replacement'] + (['automatic leaf renewal with unchanged CA and app Pods'] if profile=='home-https' else [])
            e.record('Home profile: real Avahi/libc names, ordinary browser origin/trust and complete UI lifecycle passed',**result)
        finally:
            if configured:
                # Save only bounded public diagnostics, never raw Secrets/keys.
                with contextlib.suppress(Exception):
                    status=json.loads(kube.get('configmap','platform-home-status')['data']['status.json'])
                    (e.artifacts/(profile+'-status.json')).write_text(json.dumps(status,indent=2))
                # Preserve bounded process/endpoint evidence before a cleanup
                # rollout replaces the broker. Never export Pod specs or Secrets.
                with contextlib.suppress(Exception):
                    pods=json.loads(e.kubectl('-n','platform-system','get','pods','-o','json').stdout)['items']
                    witness=[{'name':p['metadata']['name'],'uid':p['metadata']['uid'],'phase':p.get('status',{}).get('phase'),
                        'conditions':p.get('status',{}).get('conditions',[]),
                        'containers':[{'name':v['name'],'ready':v.get('ready'),'restartCount':v.get('restartCount'),'state':v.get('state'),'lastState':v.get('lastState')} for v in p.get('status',{}).get('containerStatuses',[])]}
                        for p in pods if p['metadata'].get('labels',{}).get('app.kubernetes.io/name') in ('platform','platform-private')]
                    (e.artifacts/(profile+'-processes.json')).write_text(e.redact(json.dumps(witness,indent=2)))
                if (folder/'browser-failure.txt').exists():
                    (e.artifacts/(profile+'-browser-failure.txt')).write_text(e.redact((folder/'browser-failure.txt').read_text()))
                for name in (client,agent):e.run('docker','rm','-f',name,private=True,check=False)
                e.run(ROOT/'.local/bin/helm','--kubeconfig',e.config,'upgrade','platform',ROOT/'deploy/helm/platform','-n','platform-system','--reset-values','--values',folder/'original.json','--atomic','--wait','--timeout','180s',timeout=420)
                e.start_management()
                for record in ('app.json','probe.json'):
                    if (folder/record).exists():
                        app=json.loads((folder/record).read_text())['id']
                        remaining=e.resource('deployments,services,ingresses',app)
                        if remaining:
                            release='app-'+app.replace('_','-')
                            for obj in remaining:
                                case.assertEqual(obj['metadata'].get('labels',{}).get('app.kubernetes.io/part-of'),'k8s-internal-platform')
                                case.assertEqual(obj['metadata'].get('annotations',{}).get('meta.helm.sh/release-name'),release)
                            e.run(ROOT/'.local/bin/helm','--kubeconfig',e.config,'uninstall',release,'-n','platform-apps','--wait','--timeout','60s',timeout=120)
                case.assertEqual(e.client.get('/auth/me')['administratorId'],baseline_identity,'Baseline account/session changed')
                case.assertEqual({a['id'] for a in e.client.get('/apps')['items']},baseline_apps,'Baseline applications changed')
                case.assertEqual(json.loads(e.kubectl('-n','platform-system','get','pvc','platform-metadata','-o','json').stdout)['metadata']['uid'],baseline_pvc)
                pvc=json.loads(e.kubectl('-n','platform-system','get','pvc',fresh_pvc,'--ignore-not-found','-o','json').stdout or 'null')
                if pvc:
                    case.assertEqual(pvc['metadata'].get('labels',{}).get('platform.local/e2e-run'),e.name)
                    e.kubectl('-n','platform-system','delete','pvc',fresh_pvc)
            for name in ('platform-home-bootstrap','platform-private-tls'):
                obj=kube.find('secret',name)
                if obj:
                    home.owned(obj,c);e.kubectl('-n','platform-system','delete','secret',name)
