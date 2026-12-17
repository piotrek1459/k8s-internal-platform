# Machine tokens for private deployments

M7 B allows a trusted client to follow operations or deploy a new image digest
for one existing application. The first release with machine tokens is
[v0.2.6](../../tests/experiments/2026-12-17-v0.2.6-native.md). A registry push alone leaves the running application unchanged.

## Issue a credential in the browser

1. Open the private management URL over trusted HTTPS or through the SSH-only
   loopback connection. Sign in as the administrator. The unencrypted
   `home-http` profile disables issuance and bearer authentication.
2. Select **Applications**. Confirm that the intended application has a
   successful deployment. Its latest successful image determines the repository.
3. Select **Machine tokens → Create token**. Enter a recognizable label such as
   `staging publisher`, choose the application and select **Expires in**.
4. Choose **Read status** for monitoring or **Read status and deploy** for a
   trusted publisher. The default is read-only for 24 hours. Select the shortest
   practical lifetime.
5. Select **Generate token**. Copy the value from **Save this token now** into
   the client's secret store, then select **I've saved the token**. Record the
   application ID and token ID from the list. Neither identifier is a credential.
   Closing or reloading the page loses access to the value. Revoke a lost token
   and issue a replacement.

**Deploy grants the ability to run code.** A new image can use every Secret and
volume available to that application. Restrict write access to the image
repository and issue deploy tokens only to trusted publishers. Keep the
management listener private. Separate credentials allow independent revocation.

| Capability | Read status | Read status and deploy |
| --- | --- | --- |
| Read the selected app's version and active operation ID | Yes | Yes |
| Poll state and stage for that app's operations | Yes | Yes |
| Replace the image digest within the bound repository | No | Yes |
| Read events, logs, configuration, Secret values or registry credentials | No | No |
| Change repository, configuration, replicas, storage or routing | No | No |
| Create, delete, restart or recover an app, manage tokens or inspect another app | No | No |

## Deploy a local demo by digest

This walkthrough uses the [local development installation](README.md) with a
healthy HTTP demo running v1 and its management forward open. Create a deploy
token for that demo. Run the following in a separate terminal at the project
root. Replace the sample application ID with the ID from the token list.
The shell holds only the application ID, image reference and digest.
The command reads the bearer from the terminal with echo disabled and sends it
only to the local management forward. Shell tracing, command-line secrets,
redirects, proxy settings and browser cookies are avoided.

```bash
APP_ID=app_REPLACE_WITH_THE_SELECTED_ID
IMAGE="$(./scripts/platform.sh image v2)"
DIGEST="${IMAGE##*@}"
python3 - "$APP_ID" "$DIGEST" <<'PY'
import getpass, http.client, json, re, secrets, sys, time

app, digest = sys.argv[1:]
if not re.fullmatch(r'app_[0-9a-f]{16}', app) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
    raise SystemExit('Check the application ID and published v2 digest.')
token = getpass.getpass('Machine token: ')
if not re.fullmatch(r'kip_mt_[0-9a-f]{64}', token):
    raise SystemExit('Invalid token format.')
path = '/api/v1/automation/apps/' + app

def request(method, suffix='', body=None, key=None):
    headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
    if key:
        headers['Idempotency-Key'] = key
    client = http.client.HTTPConnection('127.0.0.1', 8080, timeout=15)
    try:
        client.request(method, path + suffix, json.dumps(body) if body else None, headers)
        response = client.getresponse()
        if response.status != (202 if method == 'POST' else 200):
            raise SystemExit(f'HTTP {response.status}. Check the operation and token before retrying.')
        return json.load(response)
    finally:
        client.close()

current = request('GET')
if current['activeOperationId']:
    raise SystemExit('Resolve the active operation first.')
key = secrets.token_hex(16)
print('Request key', key, 'version', current['version'], flush=True)
accepted = request('POST', '/deployments', {'version': current['version'], 'digest': digest}, key)
operation = accepted['operationId']
print('Operation', operation)
deadline = time.monotonic() + 390
while time.monotonic() < deadline:
    result = request('GET', '/operations/' + operation)
    print(result['state'], result['stage'])
    if result['state'] == 'succeeded':
        break
    if result['state'] in ('failed', 'needs_attention'):
        raise SystemExit('Inspect the operation in the administrator UI.')
    time.sleep(2)
else:
    raise SystemExit('Polling timed out. Check this operation before submitting another.')
PY
```

Open **Applications → the selected demo → History**. The latest successful
revision should show the v2 digest and `machine:<token ID>` under **Initiated by**.
Confirm the application response using its normal URL or the
[local application forward](README.md). Check that a second application retains
its original revision. This walkthrough uses an existing local image. The
[private CI example](../../examples/private-ci/README.md) builds and publishes
a new image and runs the deployment client on a trusted private runner.

The [v0.2.8 workstation rehearsal](../../tests/experiments/2026-12-17-v0.2.8-validation.md)
used the same publisher and client with a temporary registry and the v0.2.7
Pi. A GitHub-hosted job cannot reach that home management endpoint without
private connectivity. The separate GHCR and dedicated runner check remains
[scheduled for final validation](../../tests/manual/final-validation.md).

## API and retry contract

Administrator routes require a session cookie. Mutations also require
`X-Requested-With`. `POST /api/v1/tokens` accepts a JSON object such as
`{"label":"staging publisher","applicationId":"app_0123456789abcdef","scope":"deploy","lifetimeHours":24}`.
Labels start with an ASCII letter or digit and allow up to 64 characters,
including spaces, dots, underscores and dashes. The `kip_mt_` prefix is reserved.
The permitted lifetime is 1–2160 hours. The response includes metadata in
`token` and the one-time secret in `value`. `GET /api/v1/tokens` returns
`enabled` and metadata only. `DELETE /api/v1/tokens/{id}` is idempotent.

All three automation routes require one `Authorization: Bearer <value>` header
and no cookies. Do not send an administrator password, a bootstrap token,
a query parameter or an administrator cookie jar. A verified private HTTPS
endpoint is required outside a protected loopback connection.

| Method and path under `/api/v1/automation/apps/{id}` | Result |
| --- | --- |
| `GET` | `applicationId`, integer `version` and `activeOperationId`. |
| `POST /deployments` | Requires one `Idempotency-Key` of 1–200 bytes and JSON containing only `version` and `digest`. Returns HTTP 202 and the scoped operation location. |
| `GET /operations/{operation}` | `applicationId`, `operationId`, `state` and `stage`. Poll until `succeeded`, `failed` or `needs_attention`. |

HTTP 202 confirms durable acceptance. If the response is lost, retry with the
same token, key, version and digest. A new key submits a new intent. Reusing the
key with a changed body yields 409. A stale version yields 412. Inspect active
work before resubmission. A 503 during maintenance requires a later retry.

An expired, revoked or malformed bearer yields 401. Wrong application, insufficient
scope or a changed image repository yields 403. Foreign and missing operations
both yield 404 within the selected app. Issue a new deploy credential after an
intentional repository change. Further details are in [OpenAPI](../../api/openapi.yaml).

## Rotate or revoke

Issue a replacement, switch the client, verify access, then select **Revoke** on
the old entry and confirm. The next request with the old bearer must return 401.
Previously accepted work continues and can be followed by the administrator.
Application deletion revokes its tokens. A [disaster restore](backup-restore.md)
revokes all imported tokens, including those still valid at backup time. A
failed [in-place upgrade](platform-upgrades.md) restores the fenced source state
with its original expiry and revocation records.
