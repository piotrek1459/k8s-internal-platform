"""Real-cluster fence and isolated Linux encryption/recovery workflow."""
import json
import hashlib
from pathlib import Path
import secrets
import os
import subprocess
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from unittest.mock import patch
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
        '--mount','type=bind,source='+str(ROOT/'tests/e2e/fixtures/maintenance/monitored.py')+',target=/monitored.py,readonly',
        '--mount','type=bind,source='+str(ROOT/'tests/e2e/fixtures/maintenance/scenario.py')+',target=/scenario.py,readonly',image,
        timeout=600,private=True)
    observed=json.loads(result.stdout)
    assert observed['passed'] and observed['monitoringStoresRestored']
    assert observed['lightweightRestore'] and observed['occupiedStoreRefused']
    e.record('Linux age/SQLite/file recovery workflow: independent sandbox encrypted copy, wrong-key/occupied-target refusal, removed source, actual SIGKILL/resume, fresh identity restoration, revoked sessions and machine tokens, absent post-backup writes',checks=observed)


def upgrade_recovery(e):
    image = e.name + '-upgrade-workflow'; e.fixture_image_tags.append(image)
    e.run('docker', 'build', '-t', image, ROOT / 'tests/e2e/fixtures/maintenance', timeout=900)
    result = e.run('docker', 'run', '--rm', '--name', e.name + '-upgrade-workflow',
        '--mount', 'type=bind,source=' + str(ROOT / 'installer') + ',target=/installer,readonly',
        '--mount', 'type=bind,source=' + str(ROOT / 'broker/internal/store/migrations') + ',target=/migrations,readonly',
        '--mount', 'type=bind,source=' + str(ROOT / 'release/upgrade-baselines.json') + ',target=/baselines.json,readonly',
        '--mount', 'type=bind,source=' + str(ROOT / 'tests/e2e/fixtures/maintenance/monitored.py') + ',target=/monitored.py,readonly',
        '--mount', 'type=bind,source=' + str(ROOT / 'tests/e2e/fixtures/maintenance/upgrade-scenario.py') + ',target=/scenario.py,readonly',
        image, timeout=600, private=True)
    observed = json.loads(result.stdout)
    assert observed['monitoringFilesPreserved'] and observed['legacyHelperRecovery']
    assert observed['passed'] and observed['cases'] == 13 and observed['actualSIGKILL'] and observed['tokenMigrationAndRecovery']
    e.record('Upgrade Linux sandbox: copied age archive verification, token migration and failure recovery, cold SQLite/uploads/CA/helpers/cluster restoration and SIGKILL/resume at nine boundaries; service/Kubernetes effects modeled, no physical reboot', checks=observed)


def compatibility_index(e, reference, architecture):
    """Publish an owned index with a deliberately uncached compatibility leaf.

    containerd's default matcher accepts ARM32 on ARM64 and 386 on AMD64.
    The producer correctly exports only the native architecture; the consumer
    must use a strict platform rather than trying to read the omitted leaf.
    """
    repository, native_digest = reference.split('/', 1)[1].split('@')
    base = 'http://127.0.0.1:' + e.env['PLATFORM_REGISTRY_PORT']
    prefix = '/v2/' + repository
    def request(method, path, body=None, media=None):
        headers = {'Content-Type': media} if media else {}
        headers['Accept'] = 'application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'
        with urllib.request.urlopen(urllib.request.Request(urllib.parse.urljoin(base, path), data=body,
                                    method=method, headers=headers), timeout=30) as response:
            return response.headers, response.read()
    def encode(value): return json.dumps(value, separators=(',', ':')).encode()
    def digest(raw): return 'sha256:' + hashlib.sha256(raw).hexdigest()
    headers, raw = request('GET', prefix + '/manifests/' + native_digest)
    assert digest(raw) == native_digest
    native = json.loads(raw)
    media = native.get('mediaType', headers['Content-Type'].split(';')[0])
    _, raw_config = request('GET', prefix + '/blobs/' + native['config']['digest'])
    config = json.loads(raw_config)
    foreign = {'os': 'linux', 'architecture': 'arm', 'variant': 'v6'} if architecture == 'arm64' else {'os': 'linux', 'architecture': '386'}
    config.update(foreign)
    config.setdefault('config', {}).setdefault('Labels', {})['kip.upgrade.fixture'] = secrets.token_hex(16)
    foreign_config = encode(config); config_digest = digest(foreign_config)
    location = request('POST', prefix + '/blobs/uploads/', b'')[0]['Location']
    request('PUT', location + ('&' if '?' in location else '?') + 'digest=' + config_digest,
            foreign_config, 'application/octet-stream')
    native['config'] = {**native['config'], 'digest': config_digest, 'size': len(foreign_config)}
    foreign_manifest = encode(native); foreign_digest = digest(foreign_manifest)
    request('PUT', prefix + '/manifests/upgrade-foreign-' + secrets.token_hex(8), foreign_manifest, media)
    index = encode({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json', 'manifests': [
        {'mediaType': media, 'digest': foreign_digest, 'size': len(foreign_manifest), 'platform': foreign},
        {'mediaType': media, 'digest': native_digest, 'size': len(raw), 'platform': {'os': 'linux', 'architecture': architecture}}]})
    request('PUT', prefix + '/manifests/upgrade-index-' + secrets.token_hex(8), index, 'application/vnd.oci.image.index.v1+json')
    return digest(index), foreign_digest


def retained_demo(e, node, reference, arch, directory, image_directory):
    """Model an app still pinned to the preceding bundle on the owned K3s node."""
    from upgrade_host import recovery_layout
    cached = 'platform.local/http-demo@' + reference.split('@')[1]
    source = {'architecture': arch, 'images': {'v1': 'platform.local/http-demo@sha256:' + '0' * 64}}
    def node_export(args, **kwargs):
        # The adapter runs on the test host. Only ctr and its output file
        # belong inside the disposable node.
        target = image_directory + '/retained.tar'
        e.run('docker', 'exec', node, 'ctr', *args[1:-2], target, args[-1], private=True, **kwargs)
        e.run('docker', 'cp', node + ':' + target, args[-2], private=True)
    e.run('docker', 'exec', node, 'ctr', '-n', 'k8s.io', 'images', 'tag', reference, cached, private=True)
    try:
        with patch('upgrade_host.m.run', side_effect=node_export):
            layout = recovery_layout(directory, source, cached)
    finally:
        e.run('docker', 'exec', node, 'ctr', '-n', 'k8s.io', 'images', 'rm', cached, private=True)
    return {'reference': cached, 'digestReference': cached, 'layout': '/export/' + layout.name}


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
    import sys
    sys.path.insert(0, str(ROOT / 'installer'))
    from upgrade_host import cluster_state, UpgradeHost
    class API:
        def kube(self, *args): return json.loads(e.kubectl(*args).stdout)
    broker = json.loads(e.kubectl('-n', 'platform-system', 'get', 'deployment', 'platform', '-o', 'json').stdout)
    runtime = json.loads(e.run('docker', 'exec', node, 'ctr', '-n', 'k8s.io', 'run', '--rm', '--read-only',
        '--user', '65532:65532', broker['spec']['template']['spec']['containers'][0]['image'],
        'upgrade-contract-' + secrets.token_hex(4), '/platform', '--upgrade-contract', private=True).stdout)
    assert runtime['formatVersion'] == 1 and runtime['version'] == e.version and len(runtime['chartArtifactDigest']) == 71
    app = e.create('upgrade-hold', 'v1')
    deployment = 'app-' + app.replace('_', '-')
    app_runtime = json.loads(e.kubectl('-n', 'platform-apps', 'get', 'deployment', deployment, '-o', 'json').stdout)
    before_cluster = cluster_state(API())
    image_directory = '/tmp/upgrade-workloads-' + secrets.token_hex(8)
    image_archive = image_directory + '/workloads.oci.tar'
    arch = e.run('docker', 'info', '--format', '{{.Architecture}}', private=True).stdout.strip()
    arch = {'aarch64': 'arm64', 'x86_64': 'amd64'}.get(arch, arch)
    opened = True; created = False
    helm = [ROOT / '.local/bin/helm', '--kubeconfig', e.config]
    with tempfile.TemporaryDirectory(prefix='upgrade-held-values-') as name:
        values = Path(name) / 'values.json'
        values.write_text(e.run(*helm, 'get', 'values', 'platform', '-n', 'platform-system', '-o', 'json', private=True).stdout)
        values.chmod(0o600)
        try:
            try:
                settings = json.loads(values.read_text()) or {}
                aliases = dict(item.split('=', 1) for item in settings.get('registryAliases', '').split(',') if '=' in item)
                references = [obj['spec']['template']['spec']['containers'][0]['image'] for obj in (broker, app_runtime)]
                images = []
                for reference in references:
                    registry, rest = reference.split('/', 1)
                    images.append({'reference': reference, 'digestReference': aliases.get(registry, registry) + '/' + rest, 'insecure': True})
                index_digest, foreign_digest = compatibility_index(e, references[1], arch)
                # Recovery preserves the original repository as well as digest.
                # A cross-repository alias would instead exercise kubelet's
                # credential-verification policy for an already pulled config.
                fixture_reference = references[1].split('@')[0] + '@' + index_digest
                references.append(fixture_reference)
                images.append({'reference': fixture_reference,
                               'digestReference': images[1]['digestReference'].split('@')[0] + '@' + index_digest, 'insecure': True})
                e.run('docker', 'exec', node, 'mkdir', '-m', '700', image_directory, private=True)
                retained = retained_demo(e, node, references[1], arch, values.parent, image_directory)
                references.append(retained['reference'])
                images.append(retained)
                request = {'architecture': arch, 'maxBytes': 128 * 1024**2, 'images': images}
                cid = values.parent / 'exporter.cid'
                try:
                    result = subprocess.run(['docker', 'run', '--rm', '--cidfile', str(cid), '--read-only', '--network', 'k3d-' + e.name,
                        '--user', str(os.getuid()) + ':' + str(os.getgid()),
                        '--mount', 'type=bind,source=' + str(values.parent) + ',target=/export',
                        '-i', 'platform-broker:dev', '--export-upgrade-images', '/export/workloads.oci.tar'],
                        input=json.dumps(request).encode(), capture_output=True, timeout=240)
                finally:
                    if cid.exists():
                        container_id = cid.read_text().strip()
                        if len(container_id) == 64 and all(c in '0123456789abcdef' for c in container_id):
                            e.run('docker', 'rm', '-f', container_id, private=True, check=False)
                assert result.returncode == 0, 'Native recovery image export failed; no credentials are included in diagnostics'
                archive = values.parent / 'workloads.oci.tar'
                with tarfile.open(archive) as content:
                    index = json.load(content.extractfile('index.json'))
                    assert {r['annotations']['org.opencontainers.image.ref.name'] for r in index['manifests']} == set(references)
                    assert {r['digest'] for r in index['manifests']} == {r.split('@')[1] for r in references}
                    assert 'blobs/sha256/' + foreign_digest.split(':')[1] not in content.getnames()
                e.run('docker', 'cp', archive, node + ':' + image_archive, private=True)
                failure = e.run('docker', 'exec', node, 'ctr', '-n', 'k8s.io', 'images', 'import', '--local', image_archive,
                                private=True, check=False)
                assert failure.returncode != 0 and foreign_digest in failure.stderr, 'Compatibility-platform negative control did not reproduce'
                class Consumer(UpgradeHost):
                    def work(self, data): return Path(image_directory)
                def native_run(args, **kwargs):
                    return e.run('docker', 'exec', node, 'ctr', *args[1:], private=True, timeout=kwargs.get('timeout', 240)).stdout.encode()
                with patch('upgrade_host.m.run', side_effect=native_run):
                    Consumer(None).import_workloads({'source': {'architecture': arch}})
                names = e.run('docker', 'exec', node, 'ctr', '-n', 'k8s.io', 'images', 'ls', '-q', private=True).stdout.splitlines()
                assert retained['reference'] in names, 'Retained local demo image lost its pinned name'
                e.record('Earlier bundled demo recovered by exact containerd digest without a platform.local registry')
                fixture_pod = e.name + '-native-import'
                try:
                    e.kubectl('-n', 'default', 'run', fixture_pod, '--image=' + fixture_reference,
                              '--image-pull-policy=Never', '--restart=Never')
                    e.kubectl('-n', 'default', 'wait', '--for=condition=Ready', 'pod/' + fixture_pod, '--timeout=90s')
                finally:
                    e.kubectl('-n', 'default', 'delete', 'pod', fixture_pod, '--ignore-not-found', '--wait=true')
                e.record('Native-only multiarch recovery archive: default compatibility matcher fails on omitted foreign manifest; production strict-platform import retains exact index and starts a Never-pull Pod', architecture=arch)
            finally:
                e.run('docker', 'exec', node, 'rm', '-rf', image_directory, private=True)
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
            # Old source brokers report unready while fenced. Recovery probes
            # their Pod directly, independently of Service Ready endpoints.
            pod = json.loads(e.kubectl('-n', 'platform-system', 'get', 'pods', '-l', 'app.kubernetes.io/name=platform', '-o', 'json').stdout)['items'][0]
            e.run('docker', 'exec', node, 'sh', '-ec', 'printf "%s" "$2" > "$1/request"',
                  'fixture', directory, json.dumps(secrets.token_hex(16)), private=True)
            health = json.loads(e.kubectl('get', '--raw', '/api/v1/namespaces/platform-system/pods/' + pod['metadata']['name'] + ':8080/proxy/healthz').stdout)
            assert health['status'] == 'ok'
            e.run('docker', 'exec', node, 'sh', '-ec', 'printf "%s" "$2" > "$1/request"',
                  'fixture', directory, json.dumps(marker), private=True)
            e.kubectl('-n', 'platform-apps', 'scale', 'deployment/' + deployment, '--replicas=0')
            e.kubectl('-n', 'platform-apps', 'wait', '--for=delete', 'pod', '-l', 'platform.local/app-id=' + app, '--timeout=120s')
            e.management.__exit__(None, None, None); opened = False
            e.run(*helm, 'upgrade', 'platform', ROOT / 'deploy/helm/platform', '-n', 'platform-system',
                  '--values', values, '--set', 'upgradeHold=true', '--set', 'resources.requests.cpu=101m',
                  '--wait', '--timeout', '180s', timeout=240, private=True)
            e.start_management(); opened = True
            assert e.client.get('/auth/me')['administratorId'] == identity
            assert cluster_state(API()) == before_cluster
            for method, route in [('POST', '/auth/session'), ('POST', '/apps'), ('PATCH', '/apps/' + app), ('DELETE', '/apps/' + app)]:
                assert e.client.request(method, route, {}, {'Idempotency-Key': secrets.token_hex(16)})[0] == 503
            held = json.loads(e.kubectl('-n', 'platform-apps', 'get', 'deployment', deployment, '-o', 'json').stdout)
            assert held['spec']['replicas'] == 0
            # Kill the actual target process while the fence remains on its PVC.
            e.crash_broker()
            assert e.client.get('/auth/me')['administratorId'] == identity
            assert e.client.request('POST', '/auth/session', {'password': e.password})[0] == 503
            e.record('Real K3s held Helm replacement and broker SIGKILL retain administrator session, Secrets/Services/routes, ready reads, stopped app writers and 503 mutation/login refusal; exact-digest archive export, containerd import and fenced source Pod health probes pass')
        finally:
            if opened: e.management.__exit__(None, None, None)
            if created: e.run('docker', 'exec', node, 'rm', '-rf', directory, private=True)
            e.run(*helm, 'upgrade', 'platform', ROOT / 'deploy/helm/platform', '-n', 'platform-system',
                  '--values', values, '--set', 'upgradeHold=false', '--wait', '--timeout', '180s', timeout=240, private=True)
            e.kubectl('-n', 'platform-apps', 'scale', 'deployment/' + deployment, '--replicas=1')
            e.start_management()
            e.delete(app)
