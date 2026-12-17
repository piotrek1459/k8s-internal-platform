"""Publish a new build, deploy over the owned loopback forward and verify live traffic."""
import hashlib
import re
import secrets
import subprocess
import sys

from support import ROOT


def private_ci(e):
    if not e.owns_cluster:
        raise RuntimeError("Private CI tests require an owned disposable cluster")
    client = e.client
    app = e.create("private-ci")
    token = None
    try:
        version = client.get("/apps/" + app)["version"]
        commit = e.run("git", "rev-parse", "HEAD").stdout.strip()
        arch = e.run("docker", "info", "--format", "{{.Architecture}}", private=True).stdout.strip()
        arch = {"aarch64": "arm64", "x86_64": "amd64"}.get(arch, arch)
        repo = "localhost:" + e.env["PLATFORM_REGISTRY_PORT"] + "/platform-demo"
        e.fixture_image_tags.append(repo + ":ci-" + commit)
        example = ROOT / "examples/private-ci"
        digest = e.run("bash", example / "publish.sh", repo, "linux/" + arch).stdout.strip()
        assert re.fullmatch("sha256:[0-9a-f]{64}", digest)
        assert client.get("/apps/" + app)["version"] == version
        e.http_version(app, "v1")

        code, issued = client.request("POST", "/tokens", {
            "label": "private-ci", "applicationId": app, "scope": "deploy", "lifetimeHours": 1})
        assert code == 201
        token = issued["token"]["id"]
        secret = issued["value"]
        e.secret_values.append(secret)
        # The child has no admin cookie jar, kubeconfig, registry auth or inherited CI secrets.
        env = {"KIP_URL": e.url, "KIP_APP_ID": app, "KIP_TOKEN": secret, "KIP_DIGEST": digest,
               "GITHUB_RUN_ID": str(secrets.randbits(60))}

        def invoke():
            r = subprocess.run([sys.executable, "-I", example / "deploy.py"], env=env, cwd=ROOT,
                               capture_output=True, text=True, timeout=450)
            output = r.stdout + r.stderr
            if secret in output or hashlib.sha256(secret.encode()).hexdigest() in output:
                raise AssertionError("Private CI exposed credential material")
            return r

        result = invoke()
        if result.returncode:
            raise AssertionError("Private CI deployment failed: " + e.redact(result.stderr))
        match = re.search(r"Accepted operation (op_[a-f0-9]{16})", result.stdout)
        assert match and f"Operation {match[1]} succeeded" in result.stdout
        assert client.get("/operations/" + match[1])["state"] == "succeeded"
        revision = client.get("/apps/" + app + "/revisions")["items"][0]
        assert revision["actor"] == "machine:" + token
        assert revision["frozenImage"] == e.image("v1").split("@")[0] + "@" + digest
        e.wait_replicas(app, 1)
        e.http_version(app, commit)
        assert client.request("DELETE", "/tokens/" + token)[0] == 204
        token = None
        denied = invoke()
        assert denied.returncode != 0 and "HTTP 401" in denied.stderr
        assert len(client.get("/apps/" + app + "/revisions")["items"]) == 2
        e.record("Private CI published a new image to the owned registry, verified v1 before admission, "
                 "polled to success, served the exact source commit and rejected a revoked credential",
                 source=commit, digest=digest, architecture=arch)
    finally:
        try:
            if token:
                client.request("DELETE", "/tokens/" + token)
        finally:
            e.delete(app)
