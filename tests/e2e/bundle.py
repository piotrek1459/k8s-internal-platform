"""Exercise the same OCI/chart artifacts used by the native release installer."""
import importlib.util
import contextlib
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import time
from types import SimpleNamespace
import urllib.request

from support import Client, ROOT, free_ports


@contextlib.contextmanager
def persistent_origin(e, config, app, log):
    services=json.loads(e.run("kubectl", "--kubeconfig", config, "-n", "platform-apps", "get", "service", "-l", "platform.local/app-id="+app, "-o", "json", private=True).stdout)["items"]
    assert len(services)==1
    port=free_ports(1)[0]
    process=subprocess.Popen(["kubectl","--kubeconfig",str(config),"-n","platform-apps","port-forward","--address","127.0.0.1","service/"+services[0]["metadata"]["name"],str(port)+":80"],stdout=log,stderr=log,start_new_session=True)
    e.forwards.append(process)
    try:
        origin=f"http://127.0.0.1:{port}"
        for _ in range(90):
            try:
                with urllib.request.urlopen(origin+"/healthz",timeout=1) as r:
                    assert r.status==200
                break
            except OSError:time.sleep(.5)
        else:raise AssertionError("Bundled persistent reference did not become ready")
        yield origin
    finally:e.stop_forward(process)


def persistent_bundle(e, config, client, metadata, log):
    # This node has imported archives and no platform.local registry. Exercise
    # the real browser wizard without pretending remote inspection can succeed.
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch()
        try:
            page=browser.new_page();page.set_default_timeout(20000)
            page.goto(client.environment.url+"/login")
            page.get_by_label("Password",exact=True).fill(e.password)
            page.get_by_role("button",name="Sign in",exact=True).click();page.wait_for_url("**/apps")
            previews=[]
            page.on("request",lambda r:previews.append(r.url) if r.url.endswith("/api/v1/images/inspect") else None)
            page.goto(client.environment.url+"/apps/new")
            page.get_by_label("Image reference").fill(metadata["PERSISTENCE_V1_IMAGE"])
            page.get_by_role("button",name="Next").click()
            page.get_by_label("Name",exact=True).fill("bundled-persistent")
            page.get_by_label("Container port").fill("8080")
            page.get_by_label("Readiness path").fill("/healthz")
            for _ in range(2):page.get_by_role("button",name="Next").click()
            page.get_by_label("Persistent storage",exact=True).check()
            page.get_by_label("Requested size",exact=True).fill("64Mi")
            page.get_by_label("Mount path",exact=True).fill("/data")
            page.get_by_role("button",name="Next").click()
            with page.expect_response(lambda r:r.url.endswith("/api/v1/apps") and r.request.method=="POST") as response:
                page.get_by_role("button",name="Deploy",exact=True).click()
            assert response.value.status==202;accepted=response.value.json()
            expect(page.get_by_text("State:",exact=True).locator("..").get_by_text("succeeded",exact=True)).to_be_visible(timeout=180000)
            assert not previews,"Native bundled deployment unexpectedly contacted a registry preview"
        finally:browser.close()
    client.poll(accepted["operationId"])
    app=accepted["applicationId"]
    original=client.get("/apps/"+app)["storage"]
    try:
        payload=b"bundled persistent upload"
        with persistent_origin(e,config,app,log) as origin:
            with urllib.request.urlopen(urllib.request.Request(origin+"/records",data=b'{"text":"bundled record"}',headers={"Content-Type":"application/json"},method="POST"),timeout=10) as r:assert r.status==201
            with urllib.request.urlopen(urllib.request.Request(origin+"/files/fixture.bin",data=payload,method="PUT"),timeout=10) as r:assert r.status==201
        client.mutate("PATCH","/apps/"+app,{"version":client.get("/apps/"+app)["version"],"image":metadata["PERSISTENCE_V2_IMAGE"]})
        with persistent_origin(e,config,app,log) as origin:
            with urllib.request.urlopen(origin+"/state",timeout=10) as r:state=json.load(r)
            assert state["version"]=="persistence-v2" and state["integrity"]=="ok"
            assert [r["text"] for r in state["records"]]==["bundled record"]
            assert state["files"]==[{"name":"fixture.bin","sha256":hashlib.sha256(payload).hexdigest()}]
            with urllib.request.urlopen(origin+"/files/fixture.bin",timeout=10) as r:assert r.read()==payload
        assert client.get("/apps/"+app)["storage"]["claimUID"]==original["claimUID"]
    finally:client.mutate("DELETE","/apps/"+app,{"version":client.get("/apps/"+app)["version"]})
    retained=client.get("/apps/"+app)["storage"]
    assert retained["state"]=="retained" and retained["claimUID"]==original["claimUID"]


def verify_bundle_installation(environment):
    e = environment
    module = importlib.util.spec_from_file_location("release_package", ROOT / "release/package.py")
    packaging = importlib.util.module_from_spec(module); module.loader.exec_module(packaging)
    architecture = e.run("docker", "info", "--format", "{{.Architecture}}", private=True).stdout.strip()
    architecture = {"aarch64": "arm64", "x86_64": "amd64"}.get(architecture, architecture)
    version = e.version
    with tempfile.TemporaryDirectory(prefix="platform-e2e-bundle-") as directory:
        folder = Path(directory); images = {}
        pins = packaging.versions()
        builder = e.name + "-builder"
        e.run("docker", "buildx", "create", "--name", builder, "--driver", "docker-container",
              "--driver-opt", "image=" + pins["BUILDKIT_IMAGE"])
        e.builders.append(builder)
        for key in ("platform", "v1", "v2", "v3", "persistence-v1", "persistence-v2"):
            tag = "platform.local/platform-broker:" + version if key == "platform" else packaging.REPOSITORIES[key] + ":" + key
            archive = folder / (key + ".oci.tar")
            args = ["docker", "buildx", "build", "--builder", builder, "--platform", "linux/" + architecture, "--provenance=false", "--tag", tag,
                    "--output", "type=oci,dest=" + str(archive), "--build-arg", "VERSION=" + (version if key == "platform" else key)]
            if key in ("v1", "v2", "v3"): args += ["--build-arg", "UNHEALTHY=" + str(key == "v3").lower()]
            args += [str(ROOT / ("broker" if key == "platform" else "tests/e2e/fixtures/persistence" if key.startswith("persistence-") else "examples/http-demo"))]
            e.run(*args, timeout=900)
            images[key] = archive
        bundle = packaging.package(version, architecture, images, folder, ROOT / ".local/bin/helm")
        extracted = folder / "extracted"; extracted.mkdir()
        with tarfile.open(bundle) as archive:
            for member in archive.getmembers():
                if not member.isfile() or "/" in member.name: raise AssertionError("Unexpected release member")
                with (extracted / member.name).open("wb") as file:
                    import shutil
                    shutil.copyfileobj(archive.extractfile(member), file)
        metadata = dict(line.split("=", 1) for line in (extracted / "release.env").read_text().splitlines())
        release_metadata = json.loads((extracted / 'release.json').read_text())
        packaging._upgrade.validate_metadata(release_metadata, metadata)
        assert release_metadata['upgradeCompatibility'] == packaging._upgrade.build_contract(ROOT)
        assert release_metadata['upgradeProtocol'] == 1
        import sys
        sys.path.insert(0, str(ROOT / 'installer'))
        import upgrade_host
        upgrade_host.verify_images(extracted, release_metadata)
        upgrade_host.extract_broker(extracted / 'platform-image.oci.tar', folder / 'native-broker')
        assert (folder / 'native-broker').read_bytes()[:4] == b'\x7fELF'
        checksums = folder / 'bundle.sha256'
        checksums.write_text(hashlib.sha256(bundle.read_bytes()).hexdigest() + '  ' + bundle.name + '\n')
        recovered_source = upgrade_host.unpack_bundle(bundle, checksums, folder / 'source-verified', release_metadata)
        assert recovered_source == release_metadata
        name = e.name + "-bundle"; port, ui = free_ports(2)
        config = ROOT / ".local" / (name + ".kubeconfig")
        e.additional.append((name, config))
        e.run("k3d", "cluster", "create", name, "--servers", "1", "--agents", "0", "--image", pins["K3S_IMAGE"], "--api-port", "127.0.0.1:" + str(port), "--kubeconfig-update-default=false", "--kubeconfig-switch-context=false", "--k3s-arg", "--secrets-encryption@server:0", "--k3s-arg", "--disable=traefik,servicelb@server:0", "--wait", "--timeout", "180s", timeout=240)
        config.write_text(e.run("k3d", "kubeconfig", "get", name, private=True).stdout);config.chmod(0o600)
        secondary_node = "k3d-" + name + "-server-0"
        e.run('docker', 'cp', folder / 'native-broker', secondary_node + ':/tmp/upgrade-broker')
        contract = json.loads(e.run('docker', 'exec', secondary_node, '/tmp/upgrade-broker', '--upgrade-contract', private=True).stdout)
        assert contract['version'] == version and contract['formatVersion'] == 1
        for key in ("platform", "v1", "v2", "v3", "persistence-v1", "persistence-v2"):
            filename = "platform-image.oci.tar" if key == "platform" else (key if key.startswith("persistence-") else "demo-"+key) + ".oci.tar"
            e.run("docker", "cp", extracted / filename, secondary_node + ":/tmp/" + filename)
            reference = metadata["PLATFORM_IMAGE" if key == "platform" else key.upper().replace("-", "_")+"_IMAGE" if key.startswith("persistence-") else "DEMO_" + key.upper() + "_IMAGE"]
            e.run("docker", "exec", secondary_node, "ctr", "--namespace", "k8s.io", "images", "import", "--local", "--digests", "--base-name", reference.split("@")[0], "/tmp/" + filename)
            imported = e.run("docker", "exec", secondary_node, "ctr", "--namespace", "k8s.io", "images", "ls", "--quiet", private=True).stdout.splitlines()
            if reference not in imported:
                raise AssertionError("Imported OCI content is missing its recorded native digest reference")
        e.run("kubectl", "--kubeconfig", config, "apply", "-f", extracted / "namespace.yaml")
        repository, digest = metadata["PLATFORM_IMAGE"].split("@")
        e.run(ROOT / ".local/bin/helm", "--kubeconfig", config, "upgrade", "--install", "platform", extracted / "platform-chart.tgz", "--namespace", "platform-system", "--create-namespace", "--set-string", "image.repository=" + repository, "--set-string", "image.digest=" + digest, "--set", "image.pullPolicy=Never", "--wait", "--timeout", "180s", timeout=240)
        log = (e.artifacts / "bundle-forward.log").open("w")
        process = subprocess.Popen(["kubectl", "--kubeconfig", str(config), "-n", "platform-system", "port-forward", "--address", "127.0.0.1", "service/platform", str(ui) + ":80"], stdout=log, stderr=log, start_new_session=True)
        e.forwards.append(process)
        try:
            url = "http://127.0.0.1:" + str(ui)
            for _ in range(90):
                try:
                    with urllib.request.urlopen(url + "/readyz", timeout=1) as response:
                        ready = json.load(response)
                    if ready["cluster"] == "available": break
                except OSError: time.sleep(0.5)
            else: raise AssertionError("Bundled platform did not become ready")
            logs = e.run("kubectl", "--kubeconfig", config, "-n", "platform-system", "logs", "deployment/platform", private=True).stdout
            token = re.search(r"(?m)^  ([A-Za-z0-9_-]{32})[ \t]*$", logs).group(1)
            e.secret_values.append(token)
            client = Client(SimpleNamespace(url=url, password=e.password))
            assert client.request("POST", "/setup", {"password": e.password}, {"Authorization": "Bearer " + token})[0] == 201
            client.login()
            assert client.get("/system")["version"] == version
            assert client.get("/system")["architecture"] == architecture
            body = {"name": "bundled-demo", "image": metadata["DEMO_V1_IMAGE"], "containerPort": 8080,
                    "profile": "http", "health": {"readinessPath": "/readyz"}, "exposure": {"mode": "internal"}}
            accepted, _ = client.mutate("POST", "/apps", body)
            app = accepted["applicationId"]
            current = client.get("/apps/" + app)
            client.mutate("PATCH", "/apps/" + app, {"version": current["version"], "image": metadata["DEMO_V2_IMAGE"]})
            resources = json.loads(e.run("kubectl", "--kubeconfig", config, "-n", "platform-apps", "get", "service", "-l", "platform.local/app-id=" + app, "-o", "json", private=True).stdout)
            service = resources["items"][0]["metadata"]["name"]
            app_port = free_ports(1)[0]
            forward = subprocess.Popen(["kubectl", "--kubeconfig", str(config), "-n", "platform-apps", "port-forward", "--address", "127.0.0.1", "service/" + service, str(app_port) + ":80"], stdout=log, stderr=log, start_new_session=True)
            e.forwards.append(forward)
            try:
                for _ in range(60):
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{app_port}/version", timeout=1) as response:
                            assert json.load(response)["version"] == "v2"
                        break
                    except OSError: time.sleep(0.5)
                else: raise AssertionError("Bundled demo did not serve HTTP")
            finally: e.stop_forward(forward)
            current = client.get("/apps/" + app)
            client.mutate("DELETE", "/apps/" + app, {"version": current["version"]})
            persistent_bundle(e, config, client, metadata, log)
        finally:
            e.stop_forward(process); log.close()
        e.record("Checksummed bundle starts the platform and HTTP/SQLite-upload demos on a fresh node without a registry; persistent update retains records/files and deletion retains the claim", architecture=architecture, version=version)
