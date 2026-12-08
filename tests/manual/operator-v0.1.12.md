> Historical v0.1.12 operator procedure. New home profiles use the current installation and browser walkthrough. This record does not describe the new profile flags.

# Manual end-to-end walkthrough: Raspberry Pi and Mac

This procedure covers release installation, initial browser setup, private LAN
HTTPS, public-image deployment through the UI, API lifecycle and failure recovery,
same-version reinstall, reboot, and fixture cleanup. Commands target **v0.1.12**
on the reference ARM64 Raspberry Pi. No repository checkout, Docker, Go, Node.js,
manual Helm deployment or operator-time measurement is required.

The requested [LAN-first browser experience](../../docs/lan-onboarding-plan.md)
is planned separately. This v0.1.12 procedure includes operator setup commands;
it does not describe the future installer-managed onboarding flow. The replacement
click-oriented guide will accompany the implemented feature.

If installation and browser login already work through SSH, complete section 1,
then continue at section 4. Existing administrator credentials remain in use.
If certificates were already created, use section 5's verification commands;
existing keys must not be overwritten. No previous acceptance directory, account,
private credential file or prepared chart is assumed.

This is a manual functional test, separate from the automated
[E2E suite](../README.md#end-to-end-workflows) and the
[system benchmark tooling](../evaluation/README.md). Planning a test does not
establish a pass; record actual results in section 13. A full run includes a real
five-minute failed-update wait and a reboot; it has no 10–15 minute limit.

| Stage | Procedure |
| --- | --- |
| Installation and browser bootstrap | [Terminals](#1-machines-terminals-and-prerequisites), [installation](#2-install-the-published-release--pi), [initial account](#3-initial-browser-account--mac-and-pi) |
| LAN preparation | [Image references](#4-obtain-the-correct-images--mac-b), [certificates](#5-create-or-verify-lan-certificates--mac-b), [listener](#6-enable-the-private-listener--pi-and-mac), [Mac DNS/trust](#7-configure-mac-dns-and-trust-then-switch-to-https--mac-b) |
| Application workflows | [UI lifecycle](#8-public-image-application-lifecycle--browser-mac-b-and-pi), [API helpers](#9-authenticate-the-api-and-define-operation-helpers--mac-b), [API lifecycle/recovery](#10-api-demo-healthy-update-failed-update-and-rollback--mac-b) |
| Completion | [Persistence](#11-same-version-reinstall-and-host-reboot--pi-and-mac), [cleanup](#12-delete-only-the-walkthrough-apps-and-revoke-the-api-session), [record](#13-record-actual-results), [troubleshooting](#14-troubleshooting-checkpoints) |

## 1. Machines, terminals and prerequisites

| Terminal | Purpose |
| --- | --- |
| Mac A | Foreground SSH management tunnel during initial setup. |
| Mac B | Bash shell for certificates, downloads, HTTPS checks and API calls. Keep this shell open to retain variables/functions. |
| Pi | A separate SSH shell for installer and Kubernetes commands. |

The Pi and Mac must be on the same permitted LAN. The examples use
`piotrek@192.168.68.227`, CIDR `192.168.68.0/24`, management hostname
`platform.home.arpa`, and port `8443`. Change these consistently if the actual
network differs; reserve the Pi address through DHCP or static configuration.

**Mac B:**

```bash
bash
set -o pipefail
PI_SSH=piotrek@192.168.68.227
PLATFORM_VERSION=v0.1.12
PKI_DIR="$HOME/platform-lan-pki"
openssl version
python3 --version
curl --version
```

OpenSSL must be version 3. If Homebrew is installed but the selected executable
is LibreSSL or an older OpenSSL:

```bash
brew install openssl@3
export PATH="$(brew --prefix openssl@3)/bin:$PATH"
openssl version
```

**Pi terminal:**

```bash
ssh piotrek@192.168.68.227
uname -m
hostname -I
cat /proc/1/comm
free -h
df -h /var/lib
pkubectl() {
  sudo /usr/local/lib/k8s-internal-platform/kubectl \
    --kubeconfig /etc/rancher/k3s/k3s.yaml "$@"
}
```

Expect `aarch64`, the intended LAN address, `systemd`, at least 2 GiB RAM and
6 GiB free space. The native installer requires a dedicated host; it refuses an
unrelated cluster or another recorded platform version. Stop on an unexpected
error and use section 14 rather than continuing through dependent steps.

## 2. Install the published release — Pi

Skip this section if v0.1.12 is already installed. An existing installation does
not require a reset for this walkthrough. Cross-version upgrades are unsupported.

```bash
sudo apt-get update
sudo apt-get install -y curl ca-certificates python3 openssl iproute2
PLATFORM_VERSION=v0.1.12
mkdir -p "$HOME/platform-$PLATFORM_VERSION"
cd "$HOME/platform-$PLATFORM_VERSION"
curl --proto '=https' --tlsv1.2 -fLO \
  "https://github.com/piotrek1459/k8s-internal-platform/releases/download/$PLATFORM_VERSION/install.sh"
curl --proto '=https' --tlsv1.2 -fLO \
  "https://github.com/piotrek1459/k8s-internal-platform/releases/download/$PLATFORM_VERSION/SHA256SUMS"
awk '$2 == "install.sh"' SHA256SUMS | sha256sum -c -
less install.sh
sudo bash install.sh --version "$PLATFORM_VERSION" --check
sudo bash install.sh --version "$PLATFORM_VERSION"
```

The checksum must report `install.sh: OK`; successful check/install exit with 0.
Both downloads share the release's trust source; the checksum is not an
independent signature. The installer downloads pinned K3s/Helm, imports native
broker/demo images and installs the platform. No registry account is needed.

Only if `--check` reports missing memory cgroups, run the preparation step,
reboot and repeat the check/install commands after reconnecting:

```bash
sudo bash install.sh --version v0.1.12 --prepare-host
# Exit 20 means preparation succeeded and a reboot is required.
sudo reboot
```

Use the `pkubectl` helper from section 1 in the **Pi terminal**:

```bash
pkubectl get nodes
pkubectl -n platform-system get pods,pvc
sudo awk -F= '$1 == "PLATFORM_VERSION" {print $2}' \
  /etc/k8s-internal-platform/release.env
```

Expect a Ready node, a Ready platform Pod, a Bound metadata PVC and `0.1.12`.
Defining the helper does not install anything; it also applies to an existing
installation. Redefine it after reconnecting to a new Pi shell.

## 3. Initial browser account — Mac and Pi

**Mac A:** keep this foreground command running:

```bash
ssh -t -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:8080:127.0.0.1:8080 piotrek@192.168.68.227 \
  'sudo /usr/local/lib/k8s-internal-platform/kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n platform-system port-forward --address 127.0.0.1 service/platform 8080:80'
```

Open `http://127.0.0.1:8080/setup` on the Mac. Retrieve the current bootstrap token
privately in the **Pi terminal**:

```bash
pkubectl -n platform-system logs deployment/platform | grep -A 3 'Bootstrap token'
```

Use the token once to create an administrator password of 12–256 characters.
The token is not the login password. Existing accounts use `/login` instead.
Do not put the token/password or token-bearing logs in the test record. Before
initial setup only, an expired unused token can be renewed with:

```bash
pkubectl -n platform-system rollout restart deployment/platform
pkubectl -n platform-system rollout status deployment/platform --timeout=120s
pkubectl -n platform-system logs deployment/platform | grep -A 3 'Bootstrap token'
```

A broker restart interrupts its Pod-bound forward; restart Mac A's tunnel if
needed. **Mac B:**

```bash
curl --noproxy '*' -fsS http://127.0.0.1:8080/readyz
```

Expect process readiness and an available cluster. The Applications page should
load after sign-in. Account creation is skipped if it already succeeded.

## 4. Obtain the correct images — Mac B

Two image sources serve different workflows:

| Workflow | Image source | Verification |
| --- | --- | --- |
| UI | Public Docker Hub `nginxinc/nginx-unprivileged`, fixed 1.28.0/1.29.0 Alpine digests below. | Port 8080, readiness `/`, HTTP 200 and `Server: nginx/VERSION`. |
| API | Release manifest's imported `platform.local/http-demo` ARM64 v1/v2/v3 images. | `/version` JSON, readiness `/readyz`; v3 intentionally fails readiness. |

The UI wizard requires registry inspection; **do not enter `platform.local` in
its image field**. That name has no registry server. The API accepts the exact
bundled digests already imported by the installer. No image build or upload is
needed. The [upstream Nginx image documentation](https://github.com/nginx/docker-nginx-unprivileged)
describes its non-root port 8080 and writable `/tmp` paths. These pinned versions
are demonstration fixtures, not a production image maintenance policy.

```bash
umask 077
WORK_DIR="$(mktemp -d "$HOME/platform-manual-e2e.XXXXXX")"
cd "$WORK_DIR"
curl --proto '=https' --tlsv1.2 -fLO \
  "https://github.com/piotrek1459/k8s-internal-platform/releases/download/$PLATFORM_VERSION/release.json"
curl --proto '=https' --tlsv1.2 -fLO \
  "https://github.com/piotrek1459/k8s-internal-platform/releases/download/$PLATFORM_VERSION/SHA256SUMS"
awk '$2 == "release.json"' SHA256SUMS | shasum -a 256 -c -
python3 -c 'import json; r=json.load(open("release.json")); assert r["version"]=="0.1.12"; print("Release:",r["version"],"Source:",r["commit"])'
IMAGE_V1="$(python3 -c 'import json; print(json.load(open("release.json"))["targets"]["arm64"]["images"]["v1"])')"
IMAGE_V2="$(python3 -c 'import json; print(json.load(open("release.json"))["targets"]["arm64"]["images"]["v2"])')"
IMAGE_V3="$(python3 -c 'import json; print(json.load(open("release.json"))["targets"]["arm64"]["images"]["v3"])')"
UI_IMAGE_V1='index.docker.io/nginxinc/nginx-unprivileged@sha256:c97ff0bf7cbae369953c6da1232ec14ad9f971d66360c5698db0856a4cd657a0'
UI_IMAGE_V2='index.docker.io/nginxinc/nginx-unprivileged@sha256:82dcf28da5a8cd97d43e8f8a64de766658b0c5fb9072368c5f0a9048c417a934'
printf 'UI first image: %s\nUI update image: %s\n' "$UI_IMAGE_V1" "$UI_IMAGE_V2"
```

Expect `release.json: OK` and source
`0fcf7134d905cccfa33b67bd5cbd571d3d409418`. These two public index digests were
verified on 2026-12-03 to include Linux ARM64 and AMD64. Their ARM64 leaf digests
are respectively `sha256:19be09ca56910c821781a71c51f2406f0a165bba0bfd92610a2c725aa7772f8b`
and `sha256:3d7109bf083bd48267286a3f4354be1ccb6eec8ac95b3ce0a12c1a3d675e5e70`.
The container runtime selects the native manifest from the pinned index. A running
Pod's resolved image ID may therefore differ from the index reference recorded
in its specification; retain both when checking identity.

If a public digest becomes unavailable, record the registry failure. Select and
record a replacement before the run; do not silently substitute `latest`.

## 5. Create or verify LAN certificates — Mac B

OpenSSL 3 is required. The CA private key stays on the Mac; the Pi receives only
the server certificate and its private key. Existing institutional certificates
can replace this example if they cover the management hostname and wildcard app
domain and satisfy the [certificate contract](../../docs/private-lan.md#listener-and-certificate-contract).

**New PKI only:** run the following block if `$PKI_DIR` does not already exist.
It refuses an existing directory instead of overwriting keys.

```bash
(
  set -eu
  umask 077
  mkdir -m 700 "$PKI_DIR"
  cd "$PKI_DIR"
  openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 3650 \
    -subj '/CN=Platform LAN CA' -keyout ca.key -out ca.crt \
    -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign'
  openssl req -newkey rsa:2048 -nodes -sha256 \
    -subj '/CN=platform.home.arpa' -keyout tls.key -out tls.csr
  cat > leaf.ext <<'CERTIFICATE'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:platform.home.arpa,DNS:*.apps.home.arpa
CERTIFICATE
  openssl x509 -req -in tls.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
    -out tls.crt -days 365 -sha256 -extfile leaf.ext
)
```

**Existing or newly created PKI:**

```bash
openssl verify -CAfile "$PKI_DIR/ca.crt" \
  -verify_hostname platform.home.arpa "$PKI_DIR/tls.crt"
openssl verify -CAfile "$PKI_DIR/ca.crt" \
  -verify_hostname manual-ui.apps.home.arpa "$PKI_DIR/tls.crt"
openssl x509 -in "$PKI_DIR/ca.crt" -noout -fingerprint -sha256
```

Both hostname checks must end in `OK`. Retain the public fingerprint for trust
verification. On failure, stop and diagnose the certificate; no TLS bypass is used.

## 6. Enable the private listener — Pi and Mac

If the installation already has the intended LAN configuration, retain its existing
TLS Secret/CA and continue with verification in section 7. Do not overwrite an
unrelated Secret. Changing installed LAN settings is not supported by this release.

**Pi terminal:** prepare a private upload directory:

```bash
umask 077
mkdir -p "$HOME/platform-lan-pki"
chmod 700 "$HOME/platform-lan-pki"
```

**Mac B:**

```bash
scp "$PKI_DIR/tls.crt" "$PKI_DIR/tls.key" "$PI_SSH:platform-lan-pki/"
```

**Pi terminal:** use `pkubectl` from section 1. If the verified installer was
downloaded into another directory, substitute that directory for
`~/platform-v0.1.12` before running the following commands:

```bash
chmod 600 "$HOME/platform-lan-pki/tls.key"
pkubectl -n platform-system create secret tls platform-private-tls \
  --cert="$HOME/platform-lan-pki/tls.crt" --key="$HOME/platform-lan-pki/tls.key"
cd "$HOME/platform-v0.1.12"
cat > private-lan.json <<'LAN_CONFIG'
{
  "address": "192.168.68.227",
  "httpsPort": 8443,
  "allowedCIDRs": ["192.168.68.0/24"],
  "managementHostname": "platform.home.arpa",
  "applicationDomain": "apps.home.arpa",
  "tlsSecretName": "platform-private-tls"
}
LAN_CONFIG
sudo bash install.sh --version v0.1.12 --lan-config private-lan.json --check
sudo bash install.sh --version v0.1.12 --lan-config private-lan.json
pkubectl -n platform-system rollout status deployment/platform-private --timeout=180s
pkubectl -n platform-system get pods
```

The listener is private IPv4 HTTPS on `192.168.68.227:8443`. It does not expose
public internet hosting.
If the Secret already exists unexpectedly, inspect its ownership and certificate
metadata before proceeding; do not delete it to make `create` pass.

## 7. Configure Mac DNS and trust, then switch to HTTPS — Mac B

Edit the Mac hosts file:

```bash
sudo nano /etc/hosts
```

Add the following entry, updating an existing entry for these names if necessary:

```text
192.168.68.227 platform.home.arpa manual-ui.apps.home.arpa manual-api.apps.home.arpa
```

Save with Ctrl+O, Enter, then exit with Ctrl+X. Hosts entries apply only to the
listed names; they do not supply wildcard DNS for other applications.

```bash
sudo dscacheutil -flushcache
sudo killall -HUP mDNSResponder
open -a 'Keychain Access' "$PKI_DIR/ca.crt"
```

Import **only `ca.crt`**, verify its SHA-256 fingerprint, then open its certificate
entry in Keychain Access and configure SSL trust. Authenticate with the Mac account
when prompted and restart the browser. The private key files are not trust inputs.
See Apple's [certificate trust instructions](https://support.apple.com/en-ca/guide/keychain-access/kyca11871/mac).
Browsers using their own certificate store require that store to trust the CA.

```bash
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS https://platform.home.arpa:8443/readyz
```

Expect a ready process and available cluster. Open
**https://platform.home.arpa:8443/login** in the Mac browser and sign in with the
existing administrator password. There must be no certificate warning. The
Applications page should load; **Private LAN** should now be enabled in the
creation wizard. Secure cookies require this HTTPS login; the old plain-HTTP
forward is no longer the authenticated access path. Mac A can now be closed
with Ctrl+C. Use the [TLS-preserving SSH fallback](../../docs/private-lan.md#ssh-fallback-renewal-and-diagnosis)
if direct LAN troubleshooting is necessary.

After HTTPS passes, remove the upload copy of the server key on the **Pi**:

```bash
rm -- "$HOME/platform-lan-pki/tls.key"
```

The key remains in the intended Kubernetes TLS Secret and private Mac PKI directory.

## 8. Public-image application lifecycle — browser, Mac B and Pi

Use the Applications page's **New application** action. If `manual-ui` or its
hostname already belongs to an app, choose another unused name and update the
hosts entry and subsequent commands consistently; do not overwrite an existing app.

1. In **Image reference**, paste `UI_IMAGE_V1` printed in section 4, including
   its full repository and digest. Select no registry credential. Click
   **Inspect image**; expect successful inspection and ARM64 support, then Next.
2. Set name **manual-ui**, container port **8080**, readiness path **/**.
3. Select **Private LAN** and hostname **manual-ui.apps.home.arpa**.
4. Leave environment variables and Secret references empty. Review and deploy.
   Wait for operation success and Ready workload status.
5. Open **https://manual-ui.apps.home.arpa:8443/**. Expect the Nginx welcome page.
   Reload the application details page and confirm the same app, revision and URL.

**Mac B:** verify the actual response:

```bash
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS -D "$WORK_DIR/ui-v1.headers" \
  https://manual-ui.apps.home.arpa:8443/ -o "$WORK_DIR/ui-v1.html"
grep -i '^server:' "$WORK_DIR/ui-v1.headers"
grep 'Welcome to nginx!' "$WORK_DIR/ui-v1.html"
```

Expect HTTP success, welcome content and `Server: nginx/1.28.0`.

In the browser, open **Update**, replace the image with `UI_IMAGE_V2`, retain one
replica and apply. Wait for success/Ready. Repeat the request:

```bash
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS -D "$WORK_DIR/ui-v2.headers" \
  https://manual-ui.apps.home.arpa:8443/ -o "$WORK_DIR/ui-v2.html"
grep -i '^server:' "$WORK_DIR/ui-v2.headers"
```

Expect `Server: nginx/1.29.0`. During bounded route convergence a previous response
may briefly appear; retry explicitly and retain failures instead of accepting only
a changed status label. Nginx serves `/`; **it has no demo `/version` endpoint**.

Continue in the UI:

- Open **History**, select the successful first image revision and choose its
  rollback action. Verify operation success and actual `nginx/1.28.0` again.
- Update replicas to **2**, then **0**, then **1**, waiting for each operation.
  Zero means Stopped and the app URL is unavailable; one must restore HTTP 200.
- Inspect the Pod names on the Pi, use **Restart**, wait for completion and
  inspect again. The Pod identity changes; the image stays on the selected digest.
- Open **Diagnostics**, then **Read logs**, **Read events** and **Inspect drift**.
  Logs/events should load and an unmodified workload should report no drift.

**Pi terminal**, before/after restart:

```bash
pkubectl -n platform-apps get deployments,pods,services,ingresses
```

The UI app uses the server defaults: requests 25m/48Mi, limits 250m/128Mi, TCP
startup and HTTP readiness `/`. Leave this app running for persistence checks.

## 9. Authenticate the API and define operation helpers — Mac B

UI and curl have separate sessions. These commands keep the API cookie in the
private work directory; the password is read through the terminal, not an argument.

```bash
PLATFORM_API=https://platform.home.arpa:8443/api/v1
PLATFORM_COOKIES="$WORK_DIR/cookies.txt"
api() {
  curl --noproxy '*' --fail-with-body --silent --show-error \
    --cacert "$PKI_DIR/ca.crt" \
    --cookie "$PLATFORM_COOKIES" --cookie-jar "$PLATFORM_COOKIES" \
    --header 'Content-Type: application/json' \
    --header 'X-Requested-With: XMLHttpRequest' "$@"
}
python3 -c 'import getpass,json; print(json.dumps({"password":getpass.getpass("Administrator password: ")}))' \
  | api --request POST --data-binary @- "$PLATFORM_API/auth/session"
api "$PLATFORM_API/auth/me"
api "$PLATFORM_API/system"
```

Expect login HTTP 204 with no body, then authenticated administrator/system JSON,
release `0.1.12`, architecture `arm64` and `private-ingress` capability.

```bash
poll_operation() {
  local operation_id="$1" expected="$2" attempt state
  for ((attempt=0; attempt<240; attempt++)); do
    api "$PLATFORM_API/operations/$operation_id" > "$WORK_DIR/operation.json" || return 1
    state="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["state"])' "$WORK_DIR/operation.json")" || return 1
    printf '%s: %s\n' "$operation_id" "$state"
    if [ "$state" = "$expected" ]; then
      python3 -m json.tool < "$WORK_DIR/operation.json"
      return 0
    fi
    case "$state" in
      succeeded|failed|needs_attention)
        python3 -m json.tool < "$WORK_DIR/operation.json"
        return 1 ;;
    esac
    sleep 2
  done
  printf 'Operation deadline exceeded; retain evidence and diagnose.\n' >&2
  return 1
}
mutate() {
  local method="$1" path="$2" body="$3" expected="${4:-succeeded}"
  REQUEST_METHOD="$method"
  REQUEST_PATH="$path"
  printf '%s' "$body" > "$WORK_DIR/request.json"
  REQUEST_KEY="$(python3 -c 'import uuid; print(uuid.uuid4())')" || return 1
  api --request "$method" --header "Idempotency-Key: $REQUEST_KEY" \
    --data-binary @"$WORK_DIR/request.json" \
    "$PLATFORM_API$path" > "$WORK_DIR/accepted.json" || {
      cat "$WORK_DIR/accepted.json"
      return 1
    }
  OPERATION_ID="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["operationId"])' "$WORK_DIR/accepted.json")" || return 1
  poll_operation "$OPERATION_ID" "$expected"
}
app_version() {
  api "$PLATFORM_API/apps/$APP_ID" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])'
}
```

An operation must reach its expected terminal state before the next mutation.
Each new call generates a new idempotency key. For an uncertain network response,
retry the same saved request/key instead of generating another:

```bash
api --request "$REQUEST_METHOD" --header "Idempotency-Key: $REQUEST_KEY" \
  --data-binary @"$WORK_DIR/request.json" "$PLATFORM_API$REQUEST_PATH"
```

The replay should return the original operation ID. It does not repeat the apply.
`needs_attention` requires diagnosis; new mutations must not bypass its lock.

## 10. API demo, healthy update, failed update and rollback — Mac B

Verify the installed bundled references in the **Pi terminal** if needed:

```bash
sudo /usr/local/lib/k8s-internal-platform/ctr -n k8s.io images list -q
```

The v1/v2/v3 values from section 4 must be present. Do not attempt registry
inspection of these local-only references. Return to **Mac B**:

```bash
CREATE_BODY="$(python3 -c 'import json,sys; print(json.dumps({"name":"manual-api","image":sys.argv[1],"profile":"http","containerPort":8080,"replicas":1,"health":{"readinessPath":"/readyz"},"exposure":{"mode":"lan","hostname":"manual-api.apps.home.arpa"}}))' "$IMAGE_V1")"
mutate POST /apps "$CREATE_BODY"
APP_ID="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["applicationId"])' "$WORK_DIR/accepted.json")"
REVISION_V1="$(api "$PLATFORM_API/apps/$APP_ID" | python3 -c 'import json,sys; print(json.load(sys.stdin)["lastSuccessfulRevision"])')"
printf 'Application ID: %s\n' "$APP_ID"
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS https://manual-api.apps.home.arpa:8443/version
```

Expect JSON with `version: v1` and a Pod hostname. The new app should also appear
in the browser. Next submit v2:

```bash
mutate PATCH "/apps/$APP_ID" "{\"version\":$(app_version),\"image\":\"$IMAGE_V2\"}"
REVISION_V2="$(api "$PLATFORM_API/apps/$APP_ID" | python3 -c 'import json,sys; print(json.load(sys.stdin)["lastSuccessfulRevision"])')"
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS https://manual-api.apps.home.arpa:8443/version
api "$PLATFORM_API/apps/$APP_ID/revisions"
```

Expect `v2`, a successful revision and the recorded exact frozen image. Submit the
**intentionally unhealthy v3** and wait for the real 300-second failure policy
plus restoration. The expected operation result here is **failed**, not succeeded:

```bash
mutate PATCH "/apps/$APP_ID" \
  "{\"version\":$(app_version),\"image\":\"$IMAGE_V3\"}" failed
cp "$WORK_DIR/operation.json" "$WORK_DIR/unhealthy-operation.json"
api "$PLATFORM_API/apps/$APP_ID" > "$WORK_DIR/after-restoration.json"
python3 - "$WORK_DIR" "$REVISION_V2" <<'CHECK_RESTORATION'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
op=json.loads((p/'unhealthy-operation.json').read_text())
app=json.loads((p/'after-restoration.json').read_text())
assert op['state']=='failed' and op['stage']=='restored', op
assert app['lastSuccessfulRevision']==sys.argv[2], app
assert app['activeOperationId']=='', app
print('Previous successful revision restored; mutation lock cleared')
CHECK_RESTORATION
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS https://manual-api.apps.home.arpa:8443/version
```

Expect actual `v2`. Retain an unexpected failure or `needs_attention` as a failed
manual case; do not edit SQLite, Helm records or readiness to manufacture a pass.
The API's `version` concurrency counter differs from the application's v1/v2 label.
Always obtain the current counter before submitting a new mutation.

Explicit rollback to the saved v1 snapshot, then restart:

```bash
mutate POST "/apps/$APP_ID/rollback" \
  "{\"version\":$(app_version),\"revisionId\":\"$REVISION_V1\"}"
mutate POST "/apps/$APP_ID/restart" "{\"version\":$(app_version)}"
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS https://manual-api.apps.home.arpa:8443/version
api "$PLATFORM_API/apps/$APP_ID" > "$WORK_DIR/before-retention.json"
api "$PLATFORM_API/apps/$APP_ID/revisions" > "$WORK_DIR/revisions-before.json"
```

Expect v1 and a changed Pod hostname after restart. Leave both apps running.

## 11. Same-version reinstall and host reboot — Pi and Mac

**Pi terminal:**

```bash
cd "$HOME/platform-v0.1.12"
sudo bash install.sh --version v0.1.12
sudo bash install.sh --version v0.1.12 --check
```

No LAN argument is supplied: the installed configuration should be retained.
**Mac B**, without logging in again:

```bash
api "$PLATFORM_API/auth/me"
api "$PLATFORM_API/apps/$APP_ID"
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS https://manual-api.apps.home.arpa:8443/version
```

Reload the browser. Original login, both apps, history and HTTPS URLs should
remain available. Record the current boot ID on the **Pi**:

```bash
cat /proc/sys/kernel/random/boot_id
```

**Mac B:** start this monitor before issuing the reboot in the other terminal.
It requires an observed outage before accepting recovered HTTPS readiness:

```bash
ready=0
offline=0
for attempt in {1..120}; do
  if curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" --connect-timeout 2 \
    --max-time 3 -fsS https://platform.home.arpa:8443/readyz; then
    if [ "$offline" = 1 ]; then
      ready=1
      break
    fi
  else
    offline=1
  fi
  sleep 2
done
[ "$ready" = 1 ] || printf 'Outage followed by recovery was not verified.\n' >&2
```

While that monitor is running, issue the reboot in the **Pi terminal**:

```bash
sudo reboot
```

The SSH shell disconnects. Wait for the Mac monitor to observe an outage followed
by successful readiness. Confirm a changed boot ID after reconnection; a process
restart alone is not host-reboot evidence. Do not manually start K3s before
recording whether automatic recovery succeeded. A missed outage or exhausted
observation window is not a passing recovery observation.

**Mac B**, after the monitor finishes:

```bash
api "$PLATFORM_API/auth/me"
api "$PLATFORM_API/apps/$APP_ID" > "$WORK_DIR/after-reboot.json"
api "$PLATFORM_API/apps/$APP_ID/revisions" > "$WORK_DIR/revisions-after.json"
python3 - "$WORK_DIR" <<'CHECK_RETENTION'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
before=json.loads((p/'before-retention.json').read_text())
after=json.loads((p/'after-reboot.json').read_text())
for field in ('id','version','lastSuccessfulRevision','desiredRevision'):
    assert before[field]==after[field], field
assert json.loads((p/'revisions-before.json').read_text())==json.loads((p/'revisions-after.json').read_text())
print('Application identity, version and revision history retained')
CHECK_RETENTION
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS https://manual-api.apps.home.arpa:8443/version
curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" \
  -fsS https://manual-ui.apps.home.arpa:8443/
```

Reload the existing browser session. Expect original login, apps/history, actual
v1 and Nginx content. Reconnect the Pi terminal, compare its boot ID, redefine
`pkubectl` from section 1 and inspect Ready Pods/Bound PVC:

```bash
ssh piotrek@192.168.68.227
cat /proc/sys/kernel/random/boot_id
```

## 12. Delete only the walkthrough apps and revoke the API session

**Browser:** delete **manual-ui**, confirm, and wait for operation success.
**Mac B:** delete the API-created app using its saved ID/current version:

```bash
mutate DELETE "/apps/$APP_ID" "{\"version\":$(app_version)}"
api "$PLATFORM_API/apps"
api "$PLATFORM_API/apps/$APP_ID/revisions" > "$WORK_DIR/deleted-app-history.json"
```

Both walkthrough apps should disappear from the active list, with API revision
history still readable. For each URL, wait for the gateway to remove the route:

```bash
for name in manual-ui manual-api; do
  status=''
  for attempt in {1..30}; do
    status="$(curl --noproxy '*' --cacert "$PKI_DIR/ca.crt" --connect-timeout 2 \
      --max-time 3 -sS -o /dev/null -w '%{http_code}' \
      "https://$name.apps.home.arpa:8443/")" || break
    [ "$status" = 404 ] && break
    sleep 1
  done
  printf '%s final status: %s (expected 404)\n' "$name" "$status"
done
api --request DELETE "$PLATFORM_API/auth/session"
rm -- "$PLATFORM_COOKIES"
```

A TLS/network failure, 502 or 503 does not establish route removal. Expect 404
for both removed routes. **Pi terminal**, with the helper from section 2:

```bash
pkubectl -n platform-apps get deployments,pods,services,ingresses
pkubectl -n platform-system get pods,pvc
```

No resources belonging to these two fixture apps should remain, including
terminating Pods. Other applications must remain untouched. The platform, account,
metadata/history and intended LAN TLS Secret remain installed. Deleting the
platform itself is not part of this test. Log out of the browser if access is no
longer required. Keep CA/private keys secure for the installed listener; do not
remove trust or DNS while other apps still use it.

## 13. Record actual results

Copy the following into a private Markdown note. Mark each case Pass/Fail/Not run,
retain exact errors/retries, and attach public identifiers, response/version
checks and relevant screenshots. Exclude passwords, tokens, cookies, kubeconfig,
private keys and Secret values. No time/step-count CSV is required.

```text
Date:
Release/source: v0.1.12 / 0fcf7134d905cccfa33b67bd5cbd571d3d409418
Host/OS/architecture:
Available disk:
Management hostname / listener / allowed CIDR:
Public image digests: as section 4, or recorded replacement
UI application ID:
API application ID:
Fresh install and initial setup: Pass / Fail / Not run
Normal trusted LAN HTTPS login and application access: Pass / Fail / Not run
UI inspect/deploy/update/rollback/scale/restart/diagnostics: Pass / Fail / Not run
API v1/v2 and explicit rollback/restart: Pass / Fail / Not run
Unhealthy v3 failed/restored, v2 response and cleared lock: Pass / Fail / Not run
Same-version reinstall, original sessions/history/URLs: Pass / Fail / Not run
Reboot, changed boot ID, automatic recovery and retained state: Pass / Fail / Not run
Fixture deletion, route 404s, history retained and session cleanup: Pass / Fail / Not run
Errors, retries, deviations and supporting evidence:
```

An existing installation may record installation/setup as previously completed,
with the actual date/release/evidence; it must not claim a fresh install during
this run. This checklist supplies administrator functional acceptance. It does
not measure usability, human operator effort or comparative productivity.
The later v0.1.15 manual follow-up was accepted in the
[2026-12-08 administrator record](../experiments/2026-12-08-home-onboarding-acceptance.md).
This historical checklist remains a template for its earlier release, rather
than an outstanding task for the accepted current baseline.

## 14. Troubleshooting checkpoints

| Symptom | Smallest useful check |
| --- | --- |
| Browser localhost unavailable | Keep Mac A open, check port conflicts, re-establish the forward after Pod replacement. |
| Setup token refused | Use current Pod logs before account creation; use the chosen password for an existing account. |
| Image inspection fails | Use the full public Nginx reference, inspect registry availability/credentials/ARM64 support; do not use the bundled local-only names in the wizard. |
| Nginx stays unready | Confirm container port 8080 and readiness `/`, not `/readyz`; inspect events/logs. |
| LAN option disabled | Check `/api/v1/system` capability and the successful LAN installer run. |
| DNS or certificate warning | Check the exact hosts entry, CA trust, SAN/expiry and Mac/Pi clocks. No `curl -k` or browser warning bypass is used. |
| 403 from LAN gateway | Check the actual Mac source address against `allowedCIDRs`; forwarded headers do not grant access. |
| 404 immediately after a new route | Allow bounded convergence; inspect Ingress hostname/class/entrypoint. |
| 502/503 | Inspect Ready endpoints, Pod readiness and the gateway; operation readiness alone does not prove a usable route. |
| 409 / 412 on mutation | Wait for active work; refetch the current application version before a new action. |
| `needs_attention` | Retain failed/frozen evidence, diagnose pending/ownership/recovery state, and use supported Retry recovery only after resolving the cause. |

**Pi terminal:**

```bash
sudo systemctl status k3s --no-pager
pkubectl get nodes
pkubectl -n platform-system get pods,pvc
pkubectl -n platform-apps get deployments,pods,services,ingresses
pkubectl -n platform-apps get events --sort-by=.lastTimestamp
pkubectl -n platform-system logs deployment/platform-private --tail=100
```

Use the UI diagnostics or application-scoped logs for the fixture app. Broker
logs on a fresh installation can include the bootstrap token; inspect them
privately. The detailed [installation](../../docs/installation.md),
[LAN contract](../../docs/private-lan.md), [UI](../../docs/user/README.md) and
[API reference](../../docs/user/api-reference.md) remain available for diagnosis.
