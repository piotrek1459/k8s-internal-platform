"""Private automation from browser issuance through a real worker deployment."""
import hashlib
import json
import secrets
import time

from broker_metrics import scrape
from support import Client


def machine_tokens(case):
    e = case.e
    client = Client(e)  # Deliberately isolated from the administrator cookie jar.
    app = e.create("machine", environment={"DEPLOYMENT_TEST": "preserved"})
    other = None
    try:
        other = e.create("machine-other")
        admin = e.client
        path = "/automation/apps/" + app
        other_path = "/automation/apps/" + other
        other_before = admin.get("/apps/" + other)
        label = "publisher-" + secrets.token_hex(4)
        with case.page("machine-tokens") as page:
            case.browser_login(page)
            page.get_by_role("link", name="Machine tokens").click()
            page.get_by_role("button", name="Create token", exact=True).click()
            page.get_by_label("Label", exact=True).fill(label)
            page.get_by_label("Application", exact=True).select_option(app)
            page.get_by_label("Access", exact=True).select_option("deploy")
            page.get_by_label("Expires in", exact=True).select_option("24")
            with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/tokens")) as issued:
                page.get_by_role("button", name="Generate token").click()
            case.assertEqual(issued.value.status, 201)
            case.assertEqual(issued.value.headers["cache-control"], "no-store")
            value = page.get_by_label("New machine token").input_value()
            e.secret_values.append(value)
            case.assertTrue(value.startswith("kip_mt_") and len(value) == 71)
            metadata = issued.value.json()["token"]
            case.assertEqual(metadata["applicationId"], app)
            page.get_by_role("button", name="I've saved the token").click()
            page.reload()
            page.get_by_text(label, exact=True).wait_for()
            case.assertEqual(page.get_by_label("New machine token").count(), 0)
            case.assertFalse(page.evaluate("v => JSON.stringify([localStorage,sessionStorage]).includes(v)", value))

            headers = {"Authorization": "Bearer " + value}
            scrape(client, headers, expected=401)
            scrape(admin, headers, expected=401)
            key = {"Idempotency-Key": secrets.token_hex(16)}
            def request(method, url, body=None, auth=headers):
                return client.request(method, url, body, {**auth, **key}, csrf=False)

            code, status = request("GET", path)
            case.assertEqual(code, 200)
            case.assertEqual(set(status), {"applicationId", "version", "activeOperationId"})
            image = e.image("v2")
            case.assertEqual(image.split("@")[0], metadata["repository"])
            body = {"digest": image.split("@")[1], "version": status["version"]}
            case.assertEqual(request("GET", other_path)[0], 403)
            case.assertEqual(request("POST", other_path + "/deployments", body)[0], 403)
            case.assertEqual(request("POST", path + "/deployments", {**body, "replicas": 0})[0], 400)
            for url in ("/tokens", "/apps", "/apps/" + app + "/logs", "/network", "/secrets",
                        "/registry-credentials", "/system", "/volumes", "/auth/me"):
                case.assertEqual(request("GET", url)[0], 401)
            case.assertEqual(admin.request("GET", path, headers=headers)[0], 401)
            case.assertEqual(admin.request("GET", "/tokens", headers=headers)[0], 401)
            code, read = admin.request("POST", "/tokens", {"label": "reader", "applicationId": app,
                                                           "scope": "read", "lifetimeHours": 1})
            case.assertEqual(code, 201)
            e.secret_values.append(read["value"])
            reader = {"Authorization": "Bearer " + read["value"]}
            case.assertEqual(request("POST", path + "/deployments", body, reader)[0], 403)
            code, accepted = request("POST", path + "/deployments", body)
            case.assertEqual(code, 202)
            code, replay = request("POST", path + "/deployments", body)
            case.assertEqual(code, 202)
            case.assertTrue(replay["deduplicated"])
            case.assertEqual(replay["operationId"], accepted["operationId"])
            poll = path + "/operations/" + accepted["operationId"]
            deadline = time.monotonic() + 180
            while True:
                code, operation = request("GET", poll, auth=reader)
                case.assertEqual(code, 200)
                case.assertEqual(set(operation), {"applicationId", "operationId", "state", "stage"})
                if operation["state"] in ("succeeded", "failed", "needs_attention"):
                    break
                case.assertLess(time.monotonic(), deadline)
                time.sleep(1)
            case.assertEqual(operation["state"], "succeeded")
            e.wait_replicas(app, 1)
            e.http_version(app, "v2")
            revision = admin.get("/apps/" + app + "/revisions")["items"][0]
            case.assertEqual(revision["actor"], "machine:" + metadata["id"])
            case.assertEqual(revision["frozenImage"], image)
            deployment = e.resource("deployments", app)[0]
            container = deployment["spec"]["template"]["spec"]["containers"][0]
            case.assertIn({"name": "DEPLOYMENT_TEST", "value": "preserved"}, container["env"])
            case.assertEqual(admin.get("/apps/" + other)["version"], other_before["version"])
            e.http_version(other, "v1")

            evidence = json.dumps([admin.get("/tokens"), admin.get("/apps/" + app + "/revisions"),
                                   admin.get("/operations/" + accepted["operationId"]), deployment])
            evidence += e.kubectl("-n", "platform-system", "logs", "deployment/platform").stdout
            for secret in (value, read["value"]):
                case.assertFalse(secret in evidence or hashlib.sha256(secret.encode()).hexdigest() in evidence,
                                 "machine credential or verifier disclosure")
            page.once("dialog", lambda dialog: dialog.accept())
            with page.expect_response(lambda r: r.request.method == "DELETE" and r.url.endswith("/tokens/" + metadata["id"])) as revoked:
                page.get_by_role("listitem").filter(has_text=label).get_by_role("button", name="Revoke").click()
            case.assertEqual(revoked.value.status, 204)
            page.get_by_role("listitem").filter(has_text=label).get_by_text("Revoked", exact=True).wait_for()
            case.assertEqual(request("POST", path + "/deployments", body)[0], 401)
            case.assertEqual(request("GET", poll, auth=reader)[0], 200)
        e.restart_broker()
        case.assertEqual(request("GET", path)[0], 401)
        case.assertEqual(request("GET", poll, auth=reader)[0], 200)
        e.delete(app)
        app = None
        case.assertEqual(request("GET", path, auth=reader)[0], 401)
        e.record("Browser machine token issued once and revoked; scoped digest deployment, worker completion, cross-app denial, redaction, restart and deletion verified")
    finally:
        if app:
            e.delete(app)
        if other:
            e.delete(other)
