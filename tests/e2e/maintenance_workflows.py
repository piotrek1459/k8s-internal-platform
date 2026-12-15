"""Real-cluster fence and isolated Linux encryption/recovery workflow."""
import json
from pathlib import Path
import secrets
import tempfile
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


def upgrade_recovery(e):
    image = e.name + '-upgrade-workflow'; e.fixture_image_tags.append(image)
    e.run('docker', 'build', '-t', image, ROOT / 'tests/e2e/fixtures/maintenance', timeout=900)
    result = e.run('docker', 'run', '--rm', '--name', e.name + '-upgrade-workflow',
        '--mount', 'type=bind,source=' + str(ROOT / 'installer') + ',target=/installer,readonly',
        '--mount', 'type=bind,source=' + str(ROOT / 'tests/e2e/fixtures/maintenance/upgrade-scenario.py') + ',target=/scenario.py,readonly',
        image, timeout=600, private=True)
    observed = json.loads(result.stdout)
    assert observed['passed'] and observed['cases'] == 10 and observed['actualSIGKILL']
    e.record('Upgrade Linux sandbox: copied age archive verification, cold SQLite/uploads/CA/helpers/cluster restoration and SIGKILL/resume at eight boundaries; service/Kubernetes effects modeled, no physical reboot', checks=observed)


def upgrade_hold(e):
    if not e.owns_cluster: raise RuntimeError('Upgrade injection requires the owned disposable cluster')
    node = 'k3d-' + e.name + '-server-0'
    pvc = json.loads(e.kubectl('-n', 'platform-system', 'get', 'pvc', 'platform-metadata', '-o', 'json').stdout)
    pv = json.loads(e.kubectl('get', 'pv', pvc['spec']['volumeName'], '-o', 'json').stdout)
    assert pv['spec']['claimRef']['uid'] == pvc['metadata']['uid']
    path = pv['spec'].get('local', pv['spec'].get('hostPath'))['path']
    assert path.startswith('/var/lib/rancher/k3s/storage/pvc-')
    directory = str(Path(path) / '.maintenance')
    identity = e.client.get('/auth/me')['administratorId']
    broker = json.loads(e.kubectl('-n', 'platform-system', 'get', 'deployment', 'platform', '-o', 'json').stdout)
    runtime = json.loads(e.run('docker', 'exec', node, 'ctr', '-n', 'k8s.io', 'run', '--rm', '--read-only',
        '--user', '65532:65532', broker['spec']['template']['spec']['containers'][0]['image'],
        'upgrade-contract-' + secrets.token_hex(4), '/platform', '--upgrade-contract', private=True).stdout)
    assert runtime['formatVersion'] == 1 and runtime['version'] == e.version and len(runtime['chartArtifactDigest']) == 71
    app = e.create('upgrade-hold', 'v1')
    deployment = 'app-' + app.replace('_', '-')
    opened = True; created = False
    helm = [ROOT / '.local/bin/helm', '--kubeconfig', e.config]
    with tempfile.TemporaryDirectory(prefix='upgrade-held-values-') as name:
        values = Path(name) / 'values.json'
        values.write_text(e.run(*helm, 'get', 'values', 'platform', '-n', 'platform-system', '-o', 'json', private=True).stdout)
        values.chmod(0o600)
        try:
            marker = 'upgrade-' + secrets.token_hex(12)
            e.run('docker', 'exec', node, 'sh', '-ec',
                  'test ! -e "$1"; mkdir "$1"; chown 65532:65532 "$1"; chmod 0700 "$1"; printf "%s" "$2" > "$1/request"',
                  'fixture', directory, json.dumps(marker), private=True)
            created = True
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                ack = e.run('docker', 'exec', node, 'cat', directory + '/ack', check=False, private=True)
                if ack.returncode == 0 and json.loads(ack.stdout) == marker: break
                time.sleep(1)
            else: raise AssertionError('Upgrade marker was not acknowledged')
            e.kubectl('-n', 'platform-apps', 'scale', 'deployment/' + deployment, '--replicas=0')
            e.kubectl('-n', 'platform-apps', 'wait', '--for=delete', 'pod', '-l', 'platform.local/app-id=' + app, '--timeout=120s')
            e.management.__exit__(None, None, None); opened = False
            e.run(*helm, 'upgrade', 'platform', ROOT / 'deploy/helm/platform', '-n', 'platform-system',
                  '--values', values, '--set', 'upgradeHold=true', '--set', 'resources.requests.cpu=101m',
                  '--wait', '--timeout', '180s', timeout=240, private=True)
            e.start_management(); opened = True
            assert e.client.get('/auth/me')['administratorId'] == identity
            for method, route in [('POST', '/auth/session'), ('POST', '/apps'), ('PATCH', '/apps/' + app), ('DELETE', '/apps/' + app)]:
                assert e.client.request(method, route, {}, {'Idempotency-Key': secrets.token_hex(16)})[0] == 503
            held = json.loads(e.kubectl('-n', 'platform-apps', 'get', 'deployment', deployment, '-o', 'json').stdout)
            assert held['spec']['replicas'] == 0
            # Kill the actual target process while the fence remains on its PVC.
            e.crash_broker()
            assert e.client.get('/auth/me')['administratorId'] == identity
            assert e.client.request('POST', '/auth/session', {'password': e.password})[0] == 503
            e.record('Real K3s held Helm replacement and broker SIGKILL retain administrator session, ready read access, stopped app writers and 503 mutation/login refusal; native containerd contract command passes')
        finally:
            if opened: e.management.__exit__(None, None, None)
            if created: e.run('docker', 'exec', node, 'rm', '-rf', directory, private=True)
            e.run(*helm, 'upgrade', 'platform', ROOT / 'deploy/helm/platform', '-n', 'platform-system',
                  '--values', values, '--set', 'upgradeHold=false', '--wait', '--timeout', '180s', timeout=240, private=True)
            e.kubectl('-n', 'platform-apps', 'scale', 'deployment/' + deployment, '--replicas=1')
            e.start_management()
            e.delete(app)
