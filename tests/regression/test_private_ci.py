"""Private publisher boundaries, TLS, transport retries and operation decisions."""
import contextlib
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import yaml


ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/private-ci"
SPEC = importlib.util.spec_from_file_location("private_deploy", EXAMPLE / "deploy.py")
ci = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ci)
APP = "app_" + "1" * 16
TOKEN = "kip_mt_" + "2" * 64
DIGEST = "sha256:" + "3" * 64
OP = "op_" + "4" * 16
STATUS = {"applicationId": APP, "version": 7, "activeOperationId": None}
RECEIPT = {"applicationId": APP, "operationId": OP}
PATH = "/api/v1/automation/apps/" + APP


class PrivateDeployment(unittest.TestCase):
    def invoke(self, client):
        with contextlib.redirect_stdout(io.StringIO()), patch.object(ci.time, "sleep"):
            ci.deploy(client, APP, DIGEST, "123")

    def test_exact_intent_and_polling(self):
        client = Mock()
        client.remaining.return_value = 10
        client.request.side_effect = [STATUS, RECEIPT] + [
            dict(RECEIPT, state=s) for s in ("queued", "running", "recovering", "succeeded")]
        self.invoke(client)
        calls = client.request.call_args_list
        self.assertEqual(calls[0].args, (PATH,))
        self.assertEqual(calls[1].args, (PATH + "/deployments",))
        self.assertEqual(calls[1].kwargs, {"body": {"version": 7, "digest": DIGEST}, "key": "github-123"})
        self.assertEqual([c.args for c in calls[2:]], [(PATH + "/operations/" + OP,)] * 4)

    def test_invalid_input_never_reaches_network(self):
        client = Mock()
        for app, digest, run in ((APP + "/../tokens", DIGEST, "123"), (APP, "demo:latest", "123"),
                                 (APP, DIGEST, TOKEN), (APP, DIGEST + "\n", "123")):
            with self.assertRaises(ci.DeploymentError):
                ci.deploy(client, app, digest, run)
        client.request.assert_not_called()

    def test_busy_or_unexpected_application_blocks_admission(self):
        for status in (dict(STATUS, activeOperationId=OP), dict(STATUS, version=True), {},
                       dict(STATUS, version=0), dict(STATUS, applicationId="other")):
            client = Mock()
            client.request.return_value = status
            with self.assertRaises(ci.DeploymentError):
                self.invoke(client)
            client.request.assert_called_once_with(PATH)

    def test_refuses_foreign_receipts_operations_and_unsuccessful_states(self):
        for answers in ([dict(RECEIPT, operationId="../../tokens")],
                        [dict(RECEIPT, applicationId="other")],
                        [RECEIPT, dict(RECEIPT, state="succeeded", operationId="other")],
                        [RECEIPT, dict(RECEIPT, state="succeeded", applicationId="other")],
                        *([RECEIPT, dict(RECEIPT, state=x)] for x in ("failed", "needs_attention", "unknown", TOKEN))):
            client = Mock()
            client.request.side_effect = [STATUS, *answers]
            with self.assertRaises(ci.DeploymentError) as raised:
                self.invoke(client)
            self.assertNotIn(TOKEN, str(raised.exception))

    def test_authorization_is_never_sent_to_public_or_insecure_peers(self):
        for url in ("http://192.168.1.2", "http://localhost:8000", "http://127.0.0.1",
                    "https://user:pass@host", "https://host/path", "https://host/?x=1", "file:///tmp/api"):
            with self.assertRaises(ci.DeploymentError):
                ci.Client(url, TOKEN)
        for ip in ("127.0.0.1", "::1", "192.168.1.1", "10.1.1.1", "172.20.0.1", "100.72.0.1", "fd00::1"):
            self.assertTrue(ci.private_peer(ip))
        for ip in ("8.8.8.8", "::ffff:8.8.8.8", "169.254.169.254", "0.0.0.0"):
            self.assertFalse(ci.private_peer(ip))
        with patch.object(ci.http.client, "HTTPSConnection") as factory:
            connection = factory.return_value
            connection.sock.getpeername.return_value = ("8.8.8.8", 443)
            with self.assertRaises(ci.DeploymentError):
                ci.Client("https://platform.example", TOKEN).request(PATH)
            connection.request.assert_not_called()
            connection.close.assert_called_once()

    def test_lost_admission_response_reuses_key_body_and_version(self):
        with patch.object(ci.http.client, "HTTPConnection") as factory, patch.object(ci.time, "sleep"):
            conn = factory.return_value
            conn.sock.getpeername.return_value = ("127.0.0.1", 8080)
            response = Mock(status=202)
            response.read.return_value = json.dumps(RECEIPT).encode()
            conn.getresponse.side_effect = [ConnectionResetError(), response]
            result = ci.Client("http://127.0.0.1:8080", TOKEN).request(
                PATH + "/deployments", body={"version": 7, "digest": DIGEST}, key="github-123")
            self.assertEqual(result, RECEIPT)
            first, second = conn.request.call_args_list
            self.assertEqual(first, second)
            self.assertEqual(first.args[3]["Idempotency-Key"], "github-123")
            self.assertNotIn("Cookie", first.args[3])

    def test_http_errors_redirects_and_malformed_replies_never_echo_body_or_retry(self):
        env = {"KIP_URL": "http://127.0.0.1:8080", "KIP_TOKEN": TOKEN, "KIP_APP_ID": APP,
               "KIP_DIGEST": DIGEST, "GITHUB_RUN_ID": "123"}
        for code in (200, 301, 307, 401, 403, 409, 412, 503):
            with patch.dict(os.environ, env, clear=True), patch.object(ci.http.client, "HTTPConnection") as factory:
                conn = factory.return_value
                conn.sock.getpeername.return_value = ("127.0.0.1", 8080)
                response = conn.getresponse.return_value
                response.status = code
                response.read.return_value = ("invalid " + TOKEN).encode()
                log = io.StringIO()
                with contextlib.redirect_stderr(log), contextlib.redirect_stdout(log):
                    self.assertEqual(ci.main(), 1)
                self.assertNotIn(TOKEN, log.getvalue())
                self.assertEqual(conn.request.call_count, 1)
                if code != 200:
                    response.read.assert_not_called()

    def test_deadline_prevents_another_poll(self):
        with patch.object(ci.http.client, "HTTPConnection") as factory, self.assertRaises(ci.DeploymentError):
            ci.Client("http://127.0.0.1:8080", TOKEN, timeout=0).request(PATH)
        factory.assert_not_called()

    def test_private_tls_requires_trusted_chain_and_matching_name(self):
        received = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                received.append(self.headers.get("Authorization") == "Bearer " + TOKEN)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(STATUS).encode())

            def log_message(self, *args):
                pass

        with tempfile.TemporaryDirectory() as name:
            key, cert = Path(name) / "key", Path(name) / "cert"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                            "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                            "-keyout", key, "-out", cert], check=True, capture_output=True)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert, key)
            with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
                server.socket = ctx.wrap_socket(server.socket, server_side=True)
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    url = f"https://localhost:{server.server_port}"
                    with self.assertRaises(ci.DeploymentError):
                        ci.Client(url, TOKEN).request(PATH)
                    with self.assertRaises(ci.DeploymentError):
                        ci.Client(url.replace("localhost", "127.0.0.1"), TOKEN, cert).request(PATH)
                    self.assertEqual(ci.Client(url, TOKEN, cert).request(PATH), STATUS)
                    self.assertEqual(received, [True])
                finally:
                    server.shutdown()
                    worker.join()


class PrivateWorkflow(unittest.TestCase):
    def test_publisher_reports_only_a_successfully_pushed_manifest_digest(self):
        with tempfile.TemporaryDirectory() as work:
            docker = Path(work) / "docker"
            docker.write_text("""#!/bin/bash
set -eu
[[ "$1 $2" == "buildx build" && " $* " == *" --push "* ]] || exit 2
while [[ "$1" != "--metadata-file" ]]; do shift; done
echo "Build output"
printf '%s' "$METADATA" > "$2"
exit "$BUILD_STATUS"
""")
            docker.chmod(0o755)
            correct = {"containerimage.digest": DIGEST}
            for data, status, ok in ((correct, 0, True), (correct, 1, False),
                                     ({"containerimage.config.digest": DIGEST}, 0, False),
                                     ({"containerimage.digest": DIGEST + "\nforged=true"}, 0, False)):
                env = dict(os.environ, PATH=work + os.pathsep + os.environ["PATH"],
                           METADATA=json.dumps(data), BUILD_STATUS=str(status))
                result = subprocess.run(["bash", EXAMPLE / "publish.sh", "ghcr.io/owner/demo", "linux/arm64"],
                                        cwd=ROOT, env=env, text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, ok, result.stderr)
                self.assertEqual(result.stdout, DIGEST + "\n" if ok else "")

    def test_trust_boundaries(self):
        doc = yaml.load((EXAMPLE / "workflow.yml").read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(list(doc["on"]), ["workflow_dispatch"])
        self.assertEqual(doc["on"]["workflow_dispatch"]["inputs"]["deploy"]["default"], "false")
        self.assertEqual(doc["permissions"], {})
        publish, deploy = (doc["jobs"][job] for job in ("publish", "deploy"))
        for job in (publish, deploy):
            for guard in ("github.event.repository.private", "github.ref == 'refs/heads/main'", "github.ref_protected"):
                self.assertIn(guard, job["if"])
        self.assertEqual(publish["permissions"], {"contents": "read", "packages": "write"})
        self.assertEqual(publish["runs-on"], "ubuntu-24.04")
        self.assertNotIn("KIP_TOKEN", str(publish))
        for step in publish["steps"]:
            if "uses" in step:
                self.assertRegex(step["uses"], "@[0-9a-f]{40}$")
            if "run" in step:
                subprocess.run(["bash", "-n"], input=step["run"], text=True, check=True)
        self.assertEqual(deploy["permissions"], {})
        self.assertEqual(deploy["environment"], "private-deployment")
        self.assertEqual(deploy["needs"], "publish")
        self.assertIn("kip-deploy", deploy["runs-on"])
        self.assertEqual(len(deploy["steps"]), 1)
        self.assertEqual(deploy["steps"][0]["run"], "python3 -I /opt/kip/deploy.py")
        self.assertEqual(deploy["steps"][0]["env"]["KIP_DIGEST"], "${{ needs.publish.outputs.digest }}")
