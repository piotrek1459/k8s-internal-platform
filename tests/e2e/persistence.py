"""Data-content and browser acceptance for separately managed application PVCs."""
import contextlib
import hashlib
import json
import secrets
import time
import urllib.request

from support import ROOT


def images(e):
    if hasattr(e, "persistence_images"):
        return e.persistence_images
    if not e.owns_cluster:
        raise RuntimeError("Persistent fixtures require an owned disposable cluster")
    port = e.env["PLATFORM_REGISTRY_PORT"]
    result = {}
    for version in ("persistence-v1", "persistence-v2"):
        local = f"localhost:{port}/persistence-demo:{version}"
        e.fixture_image_tags.append(local)
        e.run("docker", "build", "--build-arg", "VERSION="+version, "-t", local,
              ROOT/"tests/e2e/fixtures/persistence")
        e.run("docker", "push", local)
        result[version] = f"k3d-{e.name}-registry:{port}/persistence-demo:{version}"
    e.persistence_images = result
    return result


def body(image, name=None):
    return {"name": name or "persistent-"+secrets.token_hex(4), "image": image,
            "profile": "http", "containerPort": 8080, "replicas": 1,
            "health": {"readinessPath": "/healthz"}, "exposure": {"mode": "internal"},
            "storage": {"size": "64Mi", "mountPath": "/data"}}


def read_data(e, app, expected_version, note="retained database row", payload=b"retained upload\x00\xff"):
    with e.forward("forward", app, port=e.app_port, path="/healthz"):
        origin = f"http://127.0.0.1:{e.app_port}"
        with urllib.request.urlopen(origin+"/state", timeout=10) as r:
            state = json.load(r)
        assert state["version"] == expected_version, state
        assert state["integrity"] == "ok", state
        assert [row["text"] for row in state["records"]] == [note], state
        assert state["files"] == [{"name": "fixture.bin", "sha256": hashlib.sha256(payload).hexdigest()}], state
        with urllib.request.urlopen(origin+"/files/fixture.bin", timeout=10) as r:
            assert r.read() == payload
    return state


def seed_data(e, app):
    with e.forward("forward", app, port=e.app_port, path="/healthz"):
        origin = f"http://127.0.0.1:{e.app_port}"
        request = urllib.request.Request(origin+"/records", data=json.dumps({"text": "retained database row"}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request, timeout=10) as r:
            assert r.status == 201
        with urllib.request.urlopen(urllib.request.Request(origin+"/files/fixture.bin", data=b"retained upload\x00\xff", method="PUT"), timeout=10) as r:
            assert r.status == 201


def claim(e, app):
    storage = e.client.get("/apps/"+app)["storage"]
    pvc = json.loads(e.kubectl("-n", "platform-apps", "get", "pvc", storage["claimName"], "-o", "json").stdout)
    assert storage["claimUID"] == pvc["metadata"]["uid"]
    assert not pvc["metadata"].get("ownerReferences"), "PVC must remain outside the workload release"
    assert pvc["status"]["phase"] == "Bound"
    return storage, pvc


def patch_nonce(e, name, uid, value):
    pvc = json.loads(e.kubectl("-n", "platform-apps", "get", "pvc", name, "-o", "json").stdout)
    assert pvc["metadata"]["uid"] == uid, "Refusing to repair a replaced claim"
    patch = [{"op": "test", "path": "/metadata/uid", "value": uid},
             {"op": "test", "path": "/metadata/resourceVersion", "value": pvc["metadata"]["resourceVersion"]},
             {"op": "replace", "path": "/metadata/annotations/platform.local~1creation-nonce", "value": value}]
    e.kubectl("-n", "platform-apps", "patch", "pvc", name, "--type=json", "-p", json.dumps(patch))


def api_lifecycle(e):
    from resilience import drop_accepted_response
    refs = images(e)
    request = body(refs["persistence-v1"])
    key = secrets.token_hex(16)
    accepted = drop_accepted_response(e.client, request, key)
    code, replay = e.client.request("POST", "/apps", request, {"Idempotency-Key": key})
    assert code == 202 and replay["deduplicated"] and replay["applicationId"] == accepted["applicationId"]
    app = accepted["applicationId"]
    original = nonce = None
    try:
        e.client.poll(accepted["operationId"])
        seed_data(e, app)
        original, pvc = claim(e, app)
        nonce = pvc["metadata"]["annotations"]["platform.local/creation-nonce"]
        first = e.client.get("/apps/"+app)["lastSuccessfulRevision"]
        items = json.loads(e.kubectl("-n", "platform-apps", "get", "pvc", "-l", "platform.local/volume-id="+original["volumeId"], "-o", "json").stdout)["items"]
        assert len(items) == 1, "Idempotent replay allocated multiple claims"
        assert e.resource("deployments", app)[0]["spec"]["strategy"] == {"type": "Recreate"}
        current = e.client.get("/apps/"+app)
        assert e.client.request("PATCH", "/apps/"+app, {"version": current["version"], "replicas": 2}, {"Idempotency-Key": secrets.token_hex(12)})[0] == 400
        # A second live application gets its own database and claim.
        second_request=body(refs["persistence-v1"])
        second_request["replicas"]=0
        other, _ = e.client.mutate("POST", "/apps", second_request)
        try:
            second = other["applicationId"]
            stopped=e.client.get("/apps/"+second)
            assert stopped["storage"]["claimUID"] and stopped["storage"]["state"]=="pending"
            e.client.mutate("PATCH","/apps/"+second,{"version":stopped["version"],"replicas":1})
            assert claim(e, second)[0]["claimUID"] != original["claimUID"]
            with e.forward("forward", second, port=e.app_port, path="/healthz"):
                with urllib.request.urlopen(f"http://127.0.0.1:{e.app_port}/state", timeout=10) as r:
                    state = json.load(r)
                assert state["records"] == [] and state["files"] == []
        finally:
            e.delete(other["applicationId"])
        for replicas in (0, 1):
            current = e.client.get("/apps/"+app)
            e.client.mutate("PATCH", "/apps/"+app, {"version": current["version"], "replicas": replicas})
            e.wait_replicas(app, replicas)
        for action in ("restart", "reapply"):
            e.client.mutate("POST", "/apps/"+app+"/"+action, {"version": e.client.get("/apps/"+app)["version"]})
            read_data(e, app, "persistence-v1")
        e.client.mutate("PATCH", "/apps/"+app, {"version": e.client.get("/apps/"+app)["version"], "image": refs["persistence-v2"]})
        read_data(e, app, "persistence-v2")
        e.restart_broker()
        read_data(e, app, "persistence-v2")
        e.client.mutate("PATCH", "/apps/"+app, {"version": e.client.get("/apps/"+app)["version"], "environment": {"UNHEALTHY": "true"}}, terminal="failed")
        read_data(e, app, "persistence-v2")
        e.client.mutate("POST", "/apps/"+app+"/rollback", {"version": e.client.get("/apps/"+app)["version"], "revisionId": first})
        read_data(e, app, "persistence-v1")
        # A copied name/volume label does not bypass the persisted creation intent.
        patch_nonce(e, original["claimName"], original["claimUID"], "foreign-intent")
        e.client.mutate("POST", "/apps/"+app+"/restart", {"version": e.client.get("/apps/"+app)["version"]}, terminal="needs_attention")
        read_data(e, app, "persistence-v1")
        e.restart_broker()
        assert e.client.get("/operations/"+e.client.get("/apps/"+app)["activeOperationId"])["state"] == "needs_attention"
        patch_nonce(e, original["claimName"], original["claimUID"], nonce)
        code, recovered = e.client.request("POST", "/apps/"+app+"/recover", {"version": e.client.get("/apps/"+app)["version"]})
        assert code == 202
        e.client.poll(recovered["operationId"])
        read_data(e, app, "persistence-v1")
        final, final_pvc = claim(e, app)
        assert final["claimUID"] == original["claimUID"] and final_pvc["spec"]["volumeName"] == pvc["spec"]["volumeName"]
        e.delete(app)
        retained = e.client.get("/apps/"+app)["storage"]
        assert retained["state"] == "retained" and retained["claimUID"] == original["claimUID"]
        assert json.loads(e.kubectl("-n", "platform-apps", "get", "pvc", original["claimName"], "-o", "json").stdout)["metadata"]["uid"] == original["claimUID"]
        e.record("Persistent API: exclusive claims, lost-response replay, SQLite/files across lifecycle/failure/broker replacement and guarded recovery; deletion retains data", application=app, volume=original["volumeId"], claimUID=original["claimUID"])
    finally:
        if original and nonce:
            with contextlib.suppress(Exception):
                patch_nonce(e, original["claimName"], original["claimUID"], nonce)
        if app in [a["id"] for a in e.client.get("/apps")["items"]]:
            with contextlib.suppress(Exception): e.delete(app)


def browser_lifecycle(test):
    e = test.e
    refs = images(e)
    with test.page("persistent-browser") as page:
        test.browser_login(page)
        page.goto(e.url+"/apps/new")
        page.get_by_label("Image reference").fill(refs["persistence-v1"])
        page.get_by_role("button", name="Inspect image", exact=True).click()
        page.get_by_role("button", name="Next").click()
        page.get_by_label("Name", exact=True).fill("persistent-browser-"+secrets.token_hex(3))
        page.get_by_label("Readiness path").fill("/healthz")
        for _ in range(2): page.get_by_role("button", name="Next").click()
        page.get_by_label("Persistent storage", exact=True).check()
        page.get_by_label("Requested size", exact=True).fill("64Mi")
        page.get_by_label("Mount path", exact=True).fill("/data")
        page.get_by_role("button", name="Next").click()
        accepted = test.click_mutation(page, page.get_by_role("button", name="Deploy", exact=True), "POST", "/apps")
        app = accepted["applicationId"]
        try:
            test.browser_success(page, accepted, navigates=False)
            with e.forward("forward", app, port=e.app_port, path="/healthz"):
                page.goto(f"http://127.0.0.1:{e.app_port}")
                page.get_by_label("Note", exact=True).fill("browser note")
                with page.expect_response(lambda r:r.url.endswith("/records") and r.request.method=="POST"):
                    page.get_by_role("button", name="Save note", exact=True).click()
                page.get_by_label("Upload", exact=True).set_input_files({"name":"fixture.bin", "mimeType":"application/octet-stream", "buffer":b"browser upload"})
                with page.expect_response(lambda r:r.url.endswith("/files/fixture.bin") and r.request.method=="PUT"):
                    page.get_by_role("button", name="Upload file", exact=True).click()
            page.goto(e.url+"/apps/"+app)
            page.get_by_role("region", name="Persistent storage").wait_for()
            page.goto(e.url+"/apps/"+app+"/update")
            assert page.get_by_label("Replicas", exact=True).get_attribute("max") == "1"
            page.get_by_label("Image reference").fill(refs["persistence-v2"])
            polls = []
            def delay_poll(route):
                polls.append(route)
                if len(polls)>1: route.continue_()
            page.route("**/api/v1/operations/*", delay_poll)
            accepted = test.click_mutation(page, page.get_by_role("button", name="Apply update"), "PATCH", "/apps/"+app)
            deadline=time.monotonic()+10
            while not polls and time.monotonic()<deadline: page.wait_for_timeout(50)
            assert polls, "Operation page did not request its accepted operation"
            page.wait_for_timeout(2500)
            assert len(polls)==1, "Operation polling overlapped a slow response"
            delayed=e.client.get("/operations/"+accepted["operationId"])
            delayed["state"]="running"
            polls[0].fulfill(status=200,content_type="application/json",body=json.dumps(delayed))
            page.unroute("**/api/v1/operations/*", delay_poll)
            test.browser_success(page, accepted)
            read_data(e, app, "persistence-v2", note="browser note", payload=b"browser upload")
            page.goto(e.url+"/apps/"+app)
            page.on("dialog", lambda d:d.accept())
            accepted = test.click_mutation(page, page.get_by_role("button", name="Delete", exact=True), "DELETE", "/apps/"+app)
            test.browser_success(page, accepted)
            assert e.client.get("/apps/"+app)["storage"]["state"] == "retained"
            e.record("Persistent browser: storage wizard, real SQLite note/upload forms, image update with retained content and data-retaining deletion")
        finally:
            if app in [a["id"] for a in e.client.get("/apps")["items"]]:
                with contextlib.suppress(Exception): e.delete(app)


def crash_provisioning(test, after_create):
    from recovery_matrix import Barrier
    e = test.e
    reference = images(e)["persistence-v1"]
    with Barrier(e) as gate:
        gate.configure("hold-pvc")
        request = body(reference)
        code, accepted = e.client.request("POST", "/apps", request, {"Idempotency-Key": secrets.token_hex(16)})
        assert code == 202
        app = accepted["applicationId"]
        paused_container = None
        try:
            storage = e.client.get("/apps/"+app)["storage"]
            deadline = time.monotonic()+15
            while time.monotonic()<deadline:
                status = gate.status()
                if status["waiting"] and status["lastName"]==storage["claimName"]: break
                time.sleep(.1)
            else: raise AssertionError("PVC provisioning did not reach its external admission barrier")
            state = gate.state(accepted["operationId"])
            assert state["volumeReservation"]["id"]==storage["volumeId"] and state["volumeReservation"]["claimUID"]==""
            assert not state["frozen"]["frozenAt"]
            if after_create:
                # Stop the actual process before releasing admission. Kubernetes
                # then commits creation while that process cannot record its UID.
                pods = json.loads(e.kubectl("-n", "platform-system", "get", "pods", "-l", "app.kubernetes.io/name=platform", "-o", "json").stdout)["items"]
                active = [p for p in pods if not p["metadata"].get("deletionTimestamp")]
                assert len(active)==1 and active[0]["spec"]["nodeName"]=="k3d-"+e.name+"-server-0"
                paused_container = active[0]["status"]["containerStatuses"][0]["containerID"].removeprefix("containerd://")
                e.run("docker", "exec", "k3d-"+e.name+"-server-0", "ctr", "-n", "k8s.io", "tasks", "kill", "--signal", "SIGSTOP", paused_container)
                gate.configure("allow")
                deadline = time.monotonic()+10
                while time.monotonic()<deadline:
                    result = e.kubectl("-n", "platform-apps", "get", "pvc", storage["claimName"], "-o", "json", check=False)
                    if result.returncode==0:
                        created = json.loads(result.stdout);break
                    time.sleep(.1)
                else: raise AssertionError("PVC was not created before the bounded SQL crash barrier")
                state = gate.state(accepted["operationId"])
                assert state["volumeReservation"]["claimUID"]=="" and not state["frozen"]["frozenAt"]
                e.crash_broker()
                paused_container = None
            else:
                result = e.kubectl("-n", "platform-apps", "get", "pvc", storage["claimName"], "-o", "json", check=False)
                assert result.returncode!=0, "Pre-create barrier already had a PVC"
                e.crash_broker(after_kill=lambda:gate.configure("allow"))
            e.client.poll(accepted["operationId"])
            final, pvc = claim(e, app)
            assert final["volumeId"]==storage["volumeId"] and final["claimName"]==storage["claimName"]
            if after_create: assert final["claimUID"]==created["metadata"]["uid"]
            all_claims = json.loads(e.kubectl("-n", "platform-apps", "get", "pvc", "-l", "platform.local/volume-id="+storage["volumeId"], "-o", "json").stdout)["items"]
            assert len(all_claims)==1 and len(e.client.get("/apps/"+app+"/revisions")["items"])==1
            seed_data(e, app);read_data(e, app, "persistence-v1")
            e.delete(app)
            e.record("Persistent runtime SIGKILL recovered original reservation with one claim", boundary="after-create-before-SQL" if after_create else "before-PVC-create", volume=storage["volumeId"], claimUID=final["claimUID"])
        finally:
            gate.configure("allow")
            if paused_container:
                e.run("docker", "exec", "k3d-"+e.name+"-server-0", "ctr", "-n", "k8s.io", "tasks", "kill", "--signal", "SIGCONT", paused_container, check=False)
            if app in [a["id"] for a in e.client.get("/apps")["items"]]:
                with contextlib.suppress(Exception): e.delete(app)
