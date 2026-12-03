#!/usr/bin/env python3
"""Render real home/application charts and verify the host agent accepts them."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import yaml
ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('home', ROOT/'installer/home.py')
home = importlib.util.module_from_spec(spec);spec.loader.exec_module(home)
helm = sys.argv[1]
with tempfile.TemporaryDirectory() as directory:
    folder = Path(directory)
    for profile in ('home-http', 'home-https'):
        c = dict(schemaVersion=1, profile=profile, installationID='123456abcdef', interface='eth0',
                 address='192.168.10.5', subnet='192.168.10.0/24', port=8080 if profile=='home-http' else 8443,
                 managementHostname='192.168.10.5' if profile=='home-http' else 'platform-kip-123456abcdef.local',
                 applicationDomain='kip-123456abcdef.local', managementCIDRs=['192.168.10.0/24'], applicationCIDRs=['192.168.10.0/24'])
        values={'home':{'enabled':True,**c,'gatewayConfiguration':json.dumps(home.dynamic(c,c)),'caCertificate':'public CA' if profile=='home-https' else '', 'setupRevision':'a'*64,'gatewaySourceAddress':'10.42.0.1'}}
        path=folder/'home.json';path.write_text(json.dumps(values))
        command=[helm,'template','platform',str(ROOT/'deploy/helm/platform'),'--namespace','platform-system','--set','image.tag=dev','--values',str(path)]
        objects=list(yaml.safe_load_all(subprocess.check_output(command,text=True)))
        gateway=next(o for o in objects if o['kind']=='Deployment' and o['metadata']['name']=='platform-private')
        args=gateway['spec']['template']['spec']['containers'][0]['args']
        assert '--providers.file.directory=/configuration' in args
        assert '--providers.file.watch=true' in args
        assert not any(a.startswith('--providers.file.filename=') for a in args)
        assert '--providers.kubernetesingress.ingressclass=platform-home' in args
        assert '--entrypoints.private.address='+c['address']+':'+str(c['port']) in args
        assert ('--entrypoints.private.http.tls=true' in args)==(profile=='home-https')
        if profile=='home-https':
            contaminated=list(yaml.safe_load_all(subprocess.check_output(command+['--set-string','privateLAN.tlsSecretName=foreign'],text=True)))
            actual=next(o for o in contaminated if o['kind']=='Deployment' and o['metadata']['name']=='platform-private')
            assert next(v for v in actual['spec']['template']['spec']['volumes'] if v['name']=='certificates')['secret']['secretName']=='platform-private-tls'
        assert '--entrypoints.private.http.middlewares=configuration-stamp@file,private-source@file' in args
        broker=next(o for o in objects if o['kind']=='Deployment' and o['metadata']['name']=='platform')
        env={v['name']:v.get('value') for v in broker['spec']['template']['spec']['containers'][0]['env']}
        assert env['PLATFORM_SECURE_COOKIES']==str(profile=='home-https').lower()
        assert env['PLATFORM_BOOTSTRAP_FILE']=='/etc/platform-setup/setup.json'
        agent=next(o for o in objects if o['kind']=='Role' and o['metadata']['name']=='platform-home-agent')
        assert all(r['verbs'] in (['get'],['update'],['get','update']) for r in agent['rules'])
        for r in agent['rules']:
            if r['resources']==['secrets']:
                assert r['resourceNames']==['platform-private-tls'] and profile=='home-https'
        assert not any(o['kind']=='Ingress' for o in objects), 'Home management must use the exact file-provider host router'
        for override in ('home.address=0.0.0.0','home.managementCIDRs[0]=0.0.0.0/0','home.port=443','home.applicationDomain=foreign.local','privateLAN.enabled=true'):
            r=subprocess.run(command+['--set-string' if not override.startswith(('home.port=','privateLAN.enabled=')) else '--set',override],capture_output=True)
            assert r.returncode, 'Unsafe home chart accepted '+override
    identity='app_'+'a'*16;release='app-'+identity.replace('_','-')
    host='app-notes-kip-123456abcdef.local'
    command=[helm,'template',release,str(ROOT/'deploy/helm/application'),'--namespace','platform-apps','--set-string','appId='+identity,'--set','ingress.enabled=true,ingress.className=platform-home','--set-string','ingress.hostname='+host,'--values',str(ROOT/'dev/values-local.yaml')]
    # Use the chart's defaults plus an explicit immutable image selector.
    command=command[:-2]+['--set-string','image.repository=example.com/demo,image.tag=v1']
    objects=list(yaml.safe_load_all(subprocess.check_output(command,text=True)))
    for o in objects:
        o['metadata']['uid']='rendered-'+o['kind']
        o['metadata'].setdefault('annotations',{}).update({'meta.helm.sh/release-name':release,'meta.helm.sh/release-namespace':'platform-apps'})
    by_kind={kind:[o for o in objects if o['kind']==kind] for kind in ('Ingress','Service','Deployment')}
    assert home.route_names(c,by_kind['Ingress'],by_kind['Service'],by_kind['Deployment'])[host]['applicationId']==identity
print('Home HTTP/HTTPS chart, bounded RBAC and actual application discovery contract passed.')
