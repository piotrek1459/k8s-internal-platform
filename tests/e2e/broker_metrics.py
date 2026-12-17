"""Exercise the administrator's raw metrics response through the management listener."""
import urllib.error
import urllib.request

from support import Client


def scrape(client, headers=None, expected=200):
    req = urllib.request.Request(client.environment.url + "/metrics", headers=headers or {})
    try:
        response = client.http.open(req, timeout=10)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        if response.code != expected:
            raise AssertionError(f"Unexpected metrics status {response.code}, expected {expected}")
        if expected != 200:
            return
        if response.headers.get_content_type() != "text/plain" or response.headers.get("Cache-Control") != "no-store":
            raise AssertionError("Expected uncached Prometheus text")
        text = response.read().decode()
        if any(value and value in text for value in client.environment.secret_values):
            raise AssertionError("Sensitive value in broker metrics")
        return text


def completions(text, action, outcome="succeeded"):
    prefix = f'kip_operation_duration_seconds_count{{action="{action}",outcome="{outcome}"}} '
    values = [int(line[len(prefix):]) for line in text.splitlines() if line.startswith(prefix)]
    if len(values) != 1:
        raise AssertionError("Missing or repeated completion series")
    return values[0]


def private_metrics(case):
    e = case.e
    anonymous = Client(e)
    scrape(anonymous, expected=401)
    before = scrape(e.client)
    for path in ("/healthz", "/readyz", "/"):
        with anonymous.http.open(e.url + path, timeout=10) as response:
            case.assertEqual(response.code, 200)
    case.assertTrue(before == scrape(e.client), "Probes, UI or scrapes changed API metrics")
    app = e.create("metrics")
    try:
        e.http_version(app, "v1")
        created = scrape(e.client)
        case.assertTrue(app not in created and e.image("v1") not in created, "Unbounded workload label")
        case.assertEqual(completions(created, "create"), completions(before, "create") + 1)
        case.assertIn('kip_active_operations{state="running"} 0\n', created)
    finally:
        e.delete(app)
    case.assertEqual(completions(scrape(e.client), "delete"), completions(before, "delete") + 1)
    e.record("Administrator metrics counted create and delete once and excluded probes, UI and scrapes")
