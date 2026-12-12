"""Real-cluster fence and isolated Linux encryption/recovery workflow."""
import json
from pathlib import Path
import secrets
import time
from support import ROOT


def mutation_fence(e):
    if not e.owns_cluster: raise RuntimeError('Maintenance injection requires the owned disposable cluster')
    pvc=json.loads(e.kubectl('-n','platform-system','get','pvc','platform-metadata','-o','json').stdout)
    pv=json.loads(e.kubectl('get','pv',pvc['spec']['volumeName'],'-o','json').stdout)
    assert pv['spec']['claimRef']['uid']==pvc['metadata']['uid']
    path=pv['spec'].get('local',pv['spec'].get('hostPath'))['path']
    assert path.startswith('/var/lib/rancher/k3s/storage/pvc-')
    directory=str(Path(path)/'.maintenance');node='k3d-'+e.name+'-server-0'
    broker=json.loads(e.kubectl('-n','platform-system','get','pods','-l','app.kubernetes.io/name=platform','-o','json').stdout)['items'][0]['metadata']['uid']
    app=None
    try:
        code,accepted=e.client.request('POST','/apps',{'name':'fenced-'+secrets.token_hex(4),'image':e.image('v1'),
            'profile':'http','containerPort':8080,'replicas':1,'health':{'readinessPath':'/readyz'},'exposure':{'mode':'internal'}},
            {'Idempotency-Key':secrets.token_hex(16)})
        assert code==202;app=accepted['applicationId']
        operation=secrets.token_hex(16)
        e.run('docker','exec',node,'sh','-ec','test ! -e "$1"; mkdir "$1"; chown 65532:65532 "$1"; chmod 0700 "$1"; printf "%s" "$2" > "$1/request"',
              'fixture',directory,json.dumps(operation),private=True)
        deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            ack=e.run('docker','exec',node,'cat',directory+'/ack',private=True,check=False)
            if ack.returncode==0 and json.loads(ack.stdout)==operation:break
            time.sleep(1)
        else:raise AssertionError('No real broker fence acknowledgement')
        assert e.client.request('POST','/auth/session',{'password':e.password})[0]==503
        assert e.client.request('POST','/apps',{}, {'Idempotency-Key':secrets.token_hex(16)})[0]==503
        assert e.client.get('/auth/me')['administratorId']
        e.client.poll(accepted['operationId'])
        e.record('Real K3s mutation fence acknowledged after admitted handlers; accepted work completed, new writes/login refused with 503, reads retained')
    finally:
        e.run('docker','exec',node,'rm','-rf',directory,private=True,check=False)
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            pod=json.loads(e.kubectl('-n','platform-system','get','pods','-l','app.kubernetes.io/name=platform','-o','json').stdout)['items'][0]
            if any(c['type']=='Ready' and c['status']=='True' for c in pod['status'].get('conditions',[])):break
            time.sleep(1)
        assert pod['metadata']['uid']==broker
        if app:e.delete(app)


def encrypted_recovery(e):
    image=e.name+'-maintenance-workflow';e.fixture_image_tags.append(image)
    e.run('docker','build','-t',image,ROOT/'tests/e2e/fixtures/maintenance',timeout=900)
    result=e.run('docker','run','--rm','--name',e.name+'-maintenance-workflow',
        '--mount','type=bind,source='+str(ROOT/'installer')+',target=/installer,readonly',
        '--mount','type=bind,source='+str(ROOT/'tests/e2e/fixtures/maintenance/scenario.py')+',target=/scenario.py,readonly',image,
        timeout=600,private=True)
    observed=json.loads(result.stdout);assert observed['passed']
    e.record('Linux age/SQLite/file recovery workflow: independent sandbox encrypted copy, wrong-key/occupied-target refusal, removed source, actual SIGKILL/resume, fresh identity restoration, revoked sessions and absent post-backup writes',checks=observed)
