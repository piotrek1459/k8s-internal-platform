"""Private credential handling for the parent's bounded renewal/restart probes."""
import http.cookiejar
import hashlib
import socket
import ssl
import urllib.parse
import json
from pathlib import Path
import secrets
import sys
import time
import urllib.error
import urllib.request

config=json.loads(Path('/fixture/client.json').read_text())
url=config['url'].rstrip('/')
http=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

def call(method,path,body=None):
    req=urllib.request.Request(url+'/api/v1'+path,method=method,data=json.dumps(body).encode() if body is not None else None,
        headers={'Content-Type':'application/json','X-Requested-With':'fetch','Idempotency-Key':secrets.token_hex(16),'Origin':url})
    with http.open(req,timeout=15) as response:
        raw=response.read()
        return json.loads(raw) if raw else None

def mutation(method,path,body):
    accepted=call(method,path,body);deadline=time.monotonic()+300
    while True:
        op=call('GET','/operations/'+accepted['operationId'])
        if op['state'] in ('succeeded','failed','needs_attention'):
            assert op['state']=='succeeded','Probe operation did not succeed'
            return accepted
        assert time.monotonic()<deadline,'Probe operation timed out'
        time.sleep(1)

call('POST','/auth/session',{'password':config['password']})
path=Path('/fixture/probe.json')
if sys.argv[1] in ('create','create-conflict'):
    accepted=mutation('POST','/apps',{'name':config['name']+'-probe','image':config['image1'],'profile':'http','containerPort':8080,'health':{'readinessPath':'/readyz'}})
    # Only public app identity/URL is shared with the host runner. Native Linux
    # bind mounts retain the container's root UID; the parent must read this
    # record while credentials remain in the separate private client.json.
    result={'id':accepted['applicationId']};path.write_text(json.dumps(result));path.chmod(0o644)
    deadline=time.monotonic()+180
    while True:
        app=call('GET','/apps/'+result['id'])
        if sys.argv[1]=='create-conflict':
            state=call('GET','/network')['status']
            if state.get('names',{}).get(app['access']['hostname'],{}).get('state')=='conflict':
                assert app['access']['discoveryState']!='published','Conflicting name was offered as usable'
                break
        elif app['access']['discoveryState']=='published':break
        assert time.monotonic()<deadline,'Probe name was not published'
        time.sleep(2)
    result['url']=app['access']['url'];path.write_text(json.dumps(result))
else:result=json.loads(path.read_text())
if sys.argv[1]=='create-conflict':
    print(json.dumps(result));raise SystemExit(0)
if sys.argv[1]=='ready':
    deadline=time.monotonic()+180
    while call('GET','/apps/'+result['id'])['access']['discoveryState']!='published':
        assert time.monotonic()<deadline,'Conflict recovery did not publish the original name'
        time.sleep(2)
if sys.argv[1]=='delete':
    app=call('GET','/apps/'+result['id'])
    mutation('DELETE','/apps/'+result['id'],{'version':app['version']})
else:
    with http.open(result['url']+'version',timeout=15) as response:
        assert json.load(response)['version']=='v1','Probe workload response changed'
if config['profile']=='home-https' and sys.argv[1]!='delete':
    parsed=urllib.parse.urlsplit(url)
    with socket.create_connection((parsed.hostname,parsed.port),timeout=10) as raw:
        with ssl.create_default_context().wrap_socket(raw,server_hostname=parsed.hostname) as peer:
            result['peerFingerprint']=hashlib.sha256(peer.getpeercert(binary_form=True)).hexdigest()
print(json.dumps(result))
