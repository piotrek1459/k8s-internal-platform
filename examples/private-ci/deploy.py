#!/usr/bin/env python3
"""Deploy one published digest through the private machine API. Python 3.10+."""

import http.client
import ipaddress
import json
import os
import re
import ssl
import sys
import time
from urllib.parse import urlsplit


PRIVATE = tuple(map(ipaddress.ip_network, (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7",
)))
MAX_RESPONSE = 16 * 1024


class DeploymentError(Exception):
    """Only fixed messages and validated, non-secret identifiers may be logged."""


def endpoint(url):
    origin = urlsplit(url)
    if (not origin.hostname or origin.username is not None or origin.password is not None
            or origin.path not in ("", "/") or origin.query or origin.fragment
            or origin.port == 0 or any(c.isspace() for c in url)):
        raise DeploymentError("Expected a management origin without credentials or a path.")
    if origin.scheme == "https":
        return origin
    if origin.scheme == "http" and origin.hostname == "127.0.0.1" and origin.port:
        return origin
    raise DeploymentError("Use HTTPS or a protected http://127.0.0.1:PORT forward.")


def private_peer(address):
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or any(ip in network for network in PRIVATE)


class Client:
    def __init__(self, url, token, ca_file=None, timeout=420):
        self.origin = endpoint(url)
        if not re.fullmatch(r"kip_mt_[a-f0-9]{64}", token):
            raise DeploymentError("Missing or invalid machine token.")
        self.token = token
        self.tls = ssl.create_default_context(cafile=ca_file) if self.origin.scheme == "https" else None
        self.deadline = time.monotonic() + timeout

    def remaining(self):
        delay = self.deadline - time.monotonic()
        if delay <= 0:
            raise DeploymentError("Deadline exceeded. Inspect the operation before retrying.")
        return delay

    def request(self, path, *, body=None, key=None):
        headers = {"Authorization": "Bearer " + self.token}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers.update({"Content-Type": "application/json", "Idempotency-Key": key})
        # A lost POST response is ambiguous. Retry the identical bytes and key
        # without re-reading the app version or following a Location header.
        for attempt in range(3):
            timeout = min(self.remaining(), 15)
            host, port = self.origin.hostname, self.origin.port
            if self.tls:
                conn = http.client.HTTPSConnection(host, port, context=self.tls, timeout=timeout)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
            try:
                # Check the connected peer before sending the Authorization header.
                # http.client connects directly and never follows redirects.
                conn.connect()
                if not private_peer(conn.sock.getpeername()[0]):
                    raise DeploymentError("Refusing to send credentials to a public address.")
                conn.request("POST" if data else "GET", path, data, headers)
                response = conn.getresponse()
                if response.status != (202 if data else 200):
                    raise DeploymentError(f"Management API returned HTTP {response.status}.")
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise DeploymentError("Management response too large.")
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise DeploymentError("Unexpected management response.")
                return result
            except ssl.SSLError:
                raise DeploymentError("TLS verification or handshake failed.") from None
            except (OSError, http.client.HTTPException):
                if attempt == 2:
                    raise DeploymentError("Transport error. Check application history before retrying.") from None
            finally:
                conn.close()
            time.sleep(min(2 ** attempt, self.remaining()))


def deploy(client, app, digest, run_id):
    if not (re.fullmatch(r"app_[0-9a-f]{16}", app) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
            and re.fullmatch(r"[0-9]{1,20}", run_id)):
        raise DeploymentError("Invalid app ID, image digest or workflow run ID.")
    path = "/api/v1/automation/apps/" + app
    status = client.request(path)
    version = status.get("version")
    if (status.get("applicationId") != app or type(version) is not int or version < 1
            or "activeOperationId" not in status):
        raise DeploymentError("Unexpected application status.")
    if status["activeOperationId"] not in (None, ""):
        raise DeploymentError("Application already has an active operation.")
    print(f"Submitting version {version} for run {run_id}", flush=True)
    accepted = client.request(path + "/deployments", body={"version": version, "digest": digest},
                              key="github-" + run_id)
    operation = accepted.get("operationId")
    if (accepted.get("applicationId") != app or not isinstance(operation, str)
            or not re.fullmatch(r"op_[a-f0-9]{16}", operation)):
        raise DeploymentError("Unexpected deployment receipt.")
    print(f"Accepted operation {operation}", flush=True)
    previous = None
    while True:
        result = client.request(path + "/operations/" + operation)
        if result.get("applicationId") != app or result.get("operationId") != operation:
            raise DeploymentError("Unexpected operation identity.")
        state = result.get("state")
        if state in ("failed", "needs_attention"):
            raise DeploymentError(f"Operation {operation} ended in {state}.")
        if state not in ("queued", "running", "recovering", "succeeded"):
            raise DeploymentError("Unexpected operation state.")
        if state != previous:
            print(f"Operation {operation} {state}", flush=True)
            previous = state
        if state == "succeeded":
            return
        time.sleep(min(2, client.remaining()))


def main():
    try:
        client = Client(os.environ["KIP_URL"], os.environ.pop("KIP_TOKEN"), os.getenv("KIP_CA_FILE") or None)
        deploy(client, os.environ["KIP_APP_ID"], os.environ["KIP_DIGEST"], os.environ["GITHUB_RUN_ID"])
    except DeploymentError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (KeyError, ValueError, OSError, RecursionError, http.client.HTTPException):
        # Never pass environment values, server bodies or arbitrary exceptions to CI logs.
        print("Check deployment settings, CA trust and the management response.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
