"""Exercise the actual optional profile on the suite's disposable K3s node."""
import base64
import contextlib
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
import urllib.error
import urllib.parse
import urllib.request

from support import ROOT, free_ports


def eventually(check, timeout=100):
    end = time.monotonic()+timeout
    while True:
        try:
            if check():
                return
        except (OSError, ValueError):
            pass
        if time.monotonic() >= end:
            raise AssertionError('Monitoring condition did not converge: '+check.__name__)
        time.sleep(2)


@contextlib.contextmanager
def forward(e, name, port):
    local = free_ports(1)[0]
    proc = subprocess.Popen(['kubectl', '--kubeconfig', str(e.config), '--context', 'k3d-'+e.name,
                             '-n', 'observability', 'port-forward', '--address', '127.0.0.1',
                             'deployment/'+name, str(local)+':'+str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    e.forwards.append(proc)
    try:
        yield 'http://127.0.0.1:'+str(local)
    finally:
        e.stop_forward(proc)


def fetch(url, auth=None):
    req = urllib.request.Request(url)
    if auth:
        req.add_header('Authorization', 'Basic '+base64.b64encode(('admin:'+auth).encode()).decode())
    with urllib.request.urlopen(req, timeout=8) as response:
        return json.load(response)


def check_profile(case):
    e = case.e
    if not e.owns_cluster:
        raise RuntimeError('Profile test requires a disposable K3s cluster')
    sys.path.insert(0, str(ROOT/'installer'))
    try:
        import maintenance as m
        import monitoring as profile
        import monitoring_profile as spec
        import monitoring_setup as setup
    finally:
        sys.path.pop(0)
    node = 'k3d-'+e.name+'-server-0'
    identity = {'installationID': secrets.token_hex(6), 'nodeName': node}

    class Cluster(m.Host):
        def identity(self):
            return identity

        def inventory(self):
            self.verify_monitoring({'identity': identity}, (1,))

        def kube(self, *args):
            raw = e.kubectl(*args).stdout
            return json.loads(raw) if raw.strip().startswith('{') else raw.encode()

    class TestProfile(setup.Profile):
        def submit(self, args, data):
            cmd = ['kubectl', '--kubeconfig', str(e.config), '--context', 'k3d-'+e.name, *args]
            result = subprocess.run(cmd, input=json.dumps(data).encode(), capture_output=True, timeout=90)
            if result.returncode:
                raise RuntimeError('Kubernetes rejected monitoring '+data['kind'])
            return json.loads(result.stdout)

    def store(path):
        return e.run('docker', 'exec', node, 'sh', '-ec', 'test -d "$1" && test ! -L "$1"',
                     'fixture', path, private=True, check=False).returncode == 0

    with tempfile.TemporaryDirectory() as work, patch.object(m, 'STATE', Path(work)), \
            patch.object(profile, 'store_directory', store), patch.object(setup, 'capacity'):
        control = TestProfile(Cluster())
        case.assertEqual(control.status()['state'], 'disabled')
        try:
            first = control.enable()
            case.assertTrue(first['healthy'])
            case.assertEqual(control.enable(), first)
            case.assertEqual(set(first['ready']), set(spec.IMAGES))
            password = control.credentials()['password']
            e.secret_values.append(password)
            e.record('Four pinned private monitoring products Ready. Repeat enable preserved the receipt.')
            with case.assertRaises(m.MaintenanceError):
                control.disable('wrong-confirmation')
            verify_products(case, control, password, spec)
            network_isolation(e, spec)
            restart_writers(case, control, profile, m, password)
            e.kubectl('-n', 'observability', 'create', 'configmap', 'foreign', '--from-literal=value=unowned')
            with case.assertRaises(profile.InvalidProfile):
                control.disable(identity['installationID'])
            e.kubectl('-n', 'observability', 'delete', 'configmap', 'foreign')
        finally:
            if control.pending.exists() or control.receipt.exists():
                control.disable(identity['installationID'])
        case.assertEqual(control.status()['state'], 'disabled')
        case.assertFalse(control.receipt.exists() or control.pending.exists())
        e.record('Refused a wrong confirmation and foreign object. UID-guarded profile removal restored lightweight operation.')
        # Fail before a request is sent. No unrecorded resource may be adopted.
        def interrupt(args, data):
            if data['kind'] == 'Secret':
                raise InterruptedError
            return TestProfile.submit(control, args, data)
        with patch.object(control, 'submit', side_effect=interrupt), case.assertRaises(InterruptedError):
            control.enable()
        case.assertEqual(control.status()['state'], 'creating')
        case.assertEqual(control.disable(identity['installationID'])['state'], 'disabled')
        e.record('Interrupted provisioning retained a private partial inventory and permitted explicit removal.')


def verify_products(case, control, password, spec):
    e = case.e
    with forward(e, 'prometheus', 9090) as prom, forward(e, 'grafana', 3000) as grafana, \
            forward(e, 'loki', 3100) as loki:
        def query(expr):
            return fetch(prom+'/api/v1/query?'+urllib.parse.urlencode({'query': expr}))['data']['result']

        def healthy():
            return any(row['value'][1] == '1' for row in query('up{job="kip"}'))

        eventually(healthy)
        case.assertEqual(len(query('{__name__=~"kip_.+"}')), 269)
        for name in ('kip_storage_available_bytes', 'kip_host_memory_capacity_bytes'):
            case.assertGreater(float(query(name)[0]['value'][1]), 0)
        rules = fetch(prom+'/api/v1/rules')['data']['groups'][0]['rules']
        case.assertEqual({r['name'] for r in rules}, {'RepeatedDeploymentFailures', 'SustainedResourcePressure', 'PlatformScrapeDown'})
        def evaluated():
            current = fetch(prom+'/api/v1/rules')['data']['groups'][0]['rules']
            return len(current) == 3 and all(r['health'] == 'ok' for r in current)
        eventually(evaluated)
        flags = fetch(prom+'/api/v1/status/flags')['data']
        case.assertEqual(flags['storage.tsdb.retention.time'], '1d')
        case.assertEqual(flags['storage.tsdb.retention.size'], '512MiB')
        replay_rules(e)
        with urllib.request.urlopen(loki+'/config', timeout=10) as r:
            config = r.read().decode()
        case.assertIn('retention_enabled: true', config)
        case.assertRegex(config, r'(?m)^\s*retention_period: (1d|24h(?:0m0s)?)$')
        challenge_logs(case, e, loki)
        e.record('Verified effective Prometheus and Loki retention settings, refused an expired log and replayed all three alerts through firing and recovery.')
        path = grafana+'/api/dashboards/uid/kip-operations'
        with case.assertRaises(urllib.error.HTTPError) as denied:
            fetch(path)
        case.assertEqual(denied.exception.code, 401)
        dashboard = fetch(path, password)['dashboard']
        case.assertEqual(len(dashboard['panels']), 12)
        for source in ('kip-metrics', 'kip-logs'):
            case.assertEqual(fetch(grafana+'/api/datasources/uid/'+source+'/health', password)['status'], 'OK')
        e.record('Prometheus scraped all 269 bounded series, three rules loaded and both Grafana data sources passed. Dashboard required login.')
        before = {name: int(query(name)[0]['value'][1]) for name in
                  ('kip_application_desired_replicas', 'kip_application_ready_replicas')}
        app = e.create('monitor-profile')
        try:
            def replicas():
                return all(int(query(name)[0]['value'][1]) == original+1 for name, original in before.items())
            eventually(replicas)
            def summaries():
                q = urllib.parse.urlencode({'query': '{job="kip-operations"}', 'limit': 100})
                streams = fetch(loki+'/loki/api/v1/query_range?'+q)['data']['result']
                lines = [line for stream in streams for _, line in stream['values']]
                case.assertTrue(set(lines) <= {'operation action=create outcome=succeeded', 'operation action=restart outcome=succeeded'})
                return 'operation action=create outcome=succeeded' in lines
            eventually(summaries)
            for panel in dashboard['panels']:
                if panel['type'] == 'timeseries':
                    for target in panel['targets']:
                        query(target['expr'])
            dashboard_browser(e, grafana, password, dashboard)
            e.record('A real deployment changed the ready and desired counts and reached Loki as an allowlisted action and outcome through Alloy.')
        finally:
            e.delete(app)


def dashboard_browser(e, url, password, dashboard):
    """Check the operator path without exporting login details or response bodies."""
    from playwright.sync_api import sync_playwright

    phase = 'login'
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(viewport={'width': 1500, 'height': 2600})
            context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(
                (url+'/', 'blob:'+url, 'data:')) else route.abort())
            login = context.new_page()
            login.goto(url+'/login', wait_until='domcontentloaded')
            login.locator('input[name="user"]').fill('admin')
            login.locator('input[name="password"]').fill(password)
            login.locator('button[type="submit"]').first.click()
            login.wait_for_url(lambda target: '/login' not in target)
            login.close()

            phase = 'panel rendering'
            page = context.new_page()
            results = []
            page.on('response', lambda r: results.append(r) if '/api/ds/query' in r.url else None)
            page.goto(url+'/d/kip-operations/platform-operations?from=now-15m&to=now&kiosk',
                      wait_until='domcontentloaded')
            for panel in dashboard['panels']:
                page.get_by_text(panel['title'], exact=True).first.wait_for(state='visible')

            phase = 'data source queries'
            metric = summary = False
            until = time.monotonic()+30
            while time.monotonic() < until:
                page.wait_for_timeout(250)
                while results:
                    response = results.pop(0)
                    if not response.ok:
                        raise AssertionError
                    for result in response.json()['results'].values():
                        if result.get('error'):
                            raise AssertionError
                        for frame in result.get('frames', []):
                            fields = frame['schema']['fields']
                            values = frame['data']['values']
                            for field, column in zip(fields, values):
                                metric |= field['type'] == 'number' and any(v is not None for v in column)
                                summary |= 'operation action=create outcome=succeeded' in column
                if metric and summary:
                    e.record('Chromium signed in to Grafana, located all 12 panels and received metric samples and the deployment summary.')
                    return
            raise AssertionError
        except Exception:
            raise AssertionError('Grafana browser check failed during '+phase) from None
        finally:
            browser.close()


def replay_rules(e):
    data = (ROOT/'tests/e2e/fixtures/monitoring/alerts.yml').read_bytes()
    cmd = ['kubectl', '--kubeconfig', str(e.config), '--context', 'k3d-'+e.name, '-n', 'observability',
           'exec', '-i', 'deployment/prometheus', '--', 'sh', '-ec',
           'file=$(mktemp); trap \'rm -f "$file"\' EXIT; cat >"$file"; /bin/promtool test rules "$file"']
    result = subprocess.run(cmd, input=data, capture_output=True, timeout=40)
    if result.returncode or b'SUCCESS' not in result.stdout:
        raise AssertionError('Prometheus alert rule replay failed')


def challenge_logs(case, e, loki):
    def push(url, ts, *lines):
        body = {'streams': [{'stream': {'job': 'kip-operations', 'extra': 'forbidden-label'},
                             'values': [[str(ts+i), line] for i, line in enumerate(lines)]}]}
        req = urllib.request.Request(url+'/loki/api/v1/push', data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=8) as response:
            return response.status == 204

    with case.assertRaises(urllib.error.HTTPError) as old:
        push(loki, time.time_ns()-25*3600*10**9, 'expired-fixture')
    case.assertEqual(old.exception.code, 400)
    allowed = 'operation action=restart outcome=succeeded'
    with forward(e, 'alloy', 3500) as alloy:
        def submitted():
            return push(alloy, time.time_ns(), 'operation action=create outcome=succeeded forbidden-text', allowed)
        eventually(submitted, 20)

    def filtered():
        params = urllib.parse.urlencode({'query': '{job="kip-operations"}', 'limit': 100})
        streams = fetch(loki+'/loki/api/v1/query_range?'+params)['data']['result']
        case.assertNotIn('forbidden-', json.dumps(streams))
        return any(line == allowed for stream in streams for _, line in stream['values'])
    eventually(filtered)


def network_isolation(e, spec):
    # The same client must first reach the broker. Test only the three known
    # ClusterIP endpoints from a disposable, unprivileged Pod in another namespace.
    name = 'profile-boundary-'+secrets.token_hex(4)
    identity = {'spec': {'automountServiceAccountToken': False,
                         'securityContext': {'runAsNonRoot': True, 'runAsUser': 472,
                                             'seccompProfile': {'type': 'RuntimeDefault'}}}}
    script = 'nc -zw 5 platform.platform-system.svc 80 || exit 1\n'
    for service, port in spec.PORTS.items():
        script += f'nslookup {service}.observability.svc.cluster.local >/dev/null || exit 2\n'
        script += f'if nc -zw 3 {service}.observability.svc {port}; then exit 3; fi\n'
    script += 'exit 0\n'
    try:
        e.kubectl('-n', 'default', 'run', name, '--image='+spec.IMAGES['grafana'], '--image-pull-policy=IfNotPresent',
                  '--restart=Never', '--overrides='+json.dumps(identity), '--command', '--', 'sh', '-c', script)
        def finished():
            pod = json.loads(e.kubectl('-n', 'default', 'get', 'pod', name, '-o', 'json').stdout)
            if pod['status']['phase'] == 'Failed':
                raise AssertionError('Monitoring network boundary failed, exit code '+
                                     str(pod['status']['containerStatuses'][0]['state']['terminated']['exitCode']))
            return pod['status']['phase'] == 'Succeeded'
        eventually(finished, 75)
    finally:
        e.kubectl('-n', 'default', 'delete', 'pod', name, '--ignore-not-found', '--wait=true')
    e.record('Unrelated Pod reached the broker and resolved each service but could not connect to any private monitoring port.')


def restart_writers(case, control, profile, m, password):
    """Stop only profile writers. Do not call systemd or target other namespaces."""
    e = case.e
    record = profile.read(m.STATE, control.identity)
    writers, stores = profile.entries(record, m.STORAGE)
    plan = {'identity': control.identity, 'deployments': writers, 'volumes': stores, 'monitoring': record}
    # Use Prometheus's own sample timestamp, independent of workstation skew.
    with forward(e, 'prometheus', 9090) as prom:
        def previous():
            return fetch(prom+'/api/v1/query?query=timestamp%28up%7Bjob%3D%22kip%22%7D%29')['data']['result']
        eventually(previous, 30)
        sample = previous()[0]['value'][1]
    control.host.verify_monitoring(plan, (1,))
    for d in reversed(writers):
        control.host.scale_writer(plan, d, 0)
    e.kubectl('-n', 'observability', 'wait', '--for=delete', 'pod', '--all', '--timeout=180s')
    control.host.verify_monitoring(plan, (0,))
    for d in writers:
        control.host.scale_writer(plan, d, 1)
    control.wait_ready()
    control.host.verify_monitoring(plan, (1,))
    case.assertTrue(control.status()['healthy'])
    case.assertTrue(control.credentials()['password'] == password)
    with forward(e, 'prometheus', 9090) as prom, forward(e, 'loki', 3100) as loki:
        def retained_metrics():
            params = urllib.parse.urlencode({'query': 'up{job="kip"}', 'time': sample})
            rows = fetch(prom+'/api/v1/query?'+params)['data']['result']
            return rows and rows[0]['value'][1] == '1'
        def retained_logs():
            params = urllib.parse.urlencode({'query': '{job="kip-operations"}', 'limit': 100})
            streams = fetch(loki+'/loki/api/v1/query_range?'+params)['data']['result']
            return any(line == 'operation action=create outcome=succeeded' for stream in streams for _, line in stream['values'])
        eventually(retained_metrics)
        eventually(retained_logs)
    e.record('All four real writers stopped and resumed. The pre-stop Prometheus sample, Loki operation summary, credential and two volume identities survived.')
