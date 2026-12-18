# Manual E2E: installation to a working LAN application

For an existing v0.2.11 installation with monitoring enabled, use the
[private dashboard walkthrough](m8-monitoring.md). It starts with a running
platform and requires no new installation.

Application-data extension: the [M5 A SQLite/upload walkthrough](m5-persistence.md)
provides the release image references and browser steps. Its manual outcome is
recorded separately from this completed M0–M4/LAN baseline.
The [M5 B volume walkthrough](m5-volumes.md) provides the published v0.1.17
reference URL/images and retention/reuse/deletion clicks. Automated Pi validation
passed; administrator B manual acceptance was reported on 2026-12-12.
The [C backup/restore guide](../../docs/user/backup-restore.md) is the single host
maintenance procedure and includes the final browser/data acceptance checklist.
Published v0.1.19 passed backup, off-device verification and interruption recovery.
The [final validation checklist](final-validation.md) tracks the M5 physical
restore, M7 clean AMD64 installation and private GitHub Actions deployment.
These deferred checks are separate from routine browser use.

Record functional outcomes as **Pass**, **Fail** or **Not run**. This is a browser
walkthrough, not a timed usability study. Routine application management requires
neither Docker on the Pi nor Kubernetes/SSH commands.

**Validated release:** [v0.1.15](../experiments/2026-12-07-v0.1.15-home-native.md)
passed first-attempt published HTTP/HTTPS Pi installation and normal Mac browser,
lifecycle and retention checks. The installer provisions CNI ownership itself.
The earlier failed v0.1.14 result remains in its historical report. This procedure
is reusable for later manual runs. The remaining v0.1.15 checklist was accepted
in [the 2026-12-08 administrator record](../experiments/2026-12-08-home-onboarding-acceptance.md).
Its overall confirmation is reported evidence; an automated pass alone does not
fill the result table or establish independent-device observations.

## 1. Select the starting point

On macOS, allow the browser to access the local network when prompted. If Chrome
reports `ERR_ADDRESS_UNREACHABLE`, open **System Settings → Privacy & Security →
Local Network**, enable **Google Chrome**, then quit Chrome with **⌘Q** and reopen
it. This permission affects both platform and app URLs. HTTPS certificate trust
is a separate step in section 3. See [Apple's Local Network settings](https://support.apple.com/en-gb/guide/mac-help/mchla4f49138/mac).

- **Installed and initialized:** open the printed management URL, sign in with
  the existing administrator password and continue at section 4. Reinstalling
  does not reset that password; no setup code is needed again.
- **Installed, administrator not created:** continue at section 3.
- **Clean dedicated Pi/server:** complete section 2 using the validated release.
  An existing different version is not an upgrade path. Do not remove an existing
  cluster, CA, applications or data to follow this walkthrough.

Use a Mac and another compatible physical device on the same local network for
the second-client checks. Reserve the Pi's address in the router. Guest isolation,
VLAN boundaries and blocked multicast can prevent `.local` discovery. An SSH
tunnel is unnecessary. Default home policies permit the selected LAN; app visitors
need no platform account. Record release, profile, Pi OS/architecture, browser and
subnet. Keep credentials, cookies and private keys out of screenshots/reports.

## 2. Install on the clean Pi

This is the initial terminal phase. From the Mac, connect using the actual Pi
user/address, for example:

```bash
ssh piotrek@192.168.68.227
```

Run the following **on the Pi**. The version is pinned to the native-validated
release; use the same value throughout the procedure.

```bash
set -e
PLATFORM_VERSION=v0.1.15
sudo apt-get update
sudo apt-get install -y curl ca-certificates python3 openssl iproute2 less
mkdir -p ~/platform-install
cd ~/platform-install
curl --proto '=https' --tlsv1.2 -fLO \
  "https://github.com/piotrek1459/k8s-internal-platform/releases/download/$PLATFORM_VERSION/install.sh"
curl --proto '=https' --tlsv1.2 -fLO \
  "https://github.com/piotrek1459/k8s-internal-platform/releases/download/$PLATFORM_VERSION/SHA256SUMS"
awk '$2 == "install.sh"' SHA256SUMS | sha256sum -c -
less install.sh
sudo bash install.sh --version "$PLATFORM_VERSION" --profile home-https --check
sudo bash install.sh --version "$PLATFORM_VERSION" --profile home-https
```

`less` is the installer review step; press `q` to leave it. A checksum downloaded
from the same release detects corruption, not an independent publisher signature.
The installer downloads the matching bundle, K3s and Helm and provisions discovery
dependencies. Internet access is required. Docker, Go, Node.js, a domain purchase
and router port forwarding are unnecessary.

The example selects **home-https** for encrypted administration and apps. To test
trusted-LAN HTTP, select **home-http in both commands** instead; passwords/sessions
then travel unencrypted. Profile/address migration is refused. See the
[installation guide](../../docs/installation.md) for explicit interfaces/ranges or
memory-cgroup preparation. Investigate a failed preflight before continuing.

Keep the printed management URL, connection URL, public CA fingerprint and private
setup code. Record the **first** install outcome before any retry. The code expires
after one hour. If an unused code expires, rerun the same installation command with
`--renew-setup`; this is refused after account creation.

**Expected:** installation succeeds on the first attempt and prints a reachable
private address. Published v0.1.15 passed with the owned NetworkManager snippet
absent before installation; a manual retry must still be recorded separately.

## 3. Connect the browser and create the administrator

For **home-http**, open the printed private IP URL, normally
`http://PI_IP:8080/`, and proceed directly to Setup.

For **home-https**, open the printed enrollment address, normally
`http://PI_IP:8080/connect`, on the Mac:

1. On **Connect this device**, compare the displayed CA SHA-256 with the fingerprint
   from the trusted installer terminal. Stop if they differ.
2. Select **Download the public CA certificate**. Only this public certificate
   belongs on client devices; the CA private key remains on the Pi.
3. Open **Keychain Access**, select the **login** keychain, and import the downloaded
   certificate if absent. Find **Platform ID CA** using the actual installation ID.
   Open it, expand **Trust**, and enable trust for **Secure Sockets Layer (SSL)**.
   Close the certificate window and complete any macOS authentication locally.
   No spontaneous popup is required.
4. Return to the connection page and select **Test secure connection**. Expect
   **Secure connection verified from this browser.** Restart the browser if it
   cached a previous failure. Do not bypass a certificate warning.
5. Select **Continue to platform**. Expect
   `https://platform-kip-ID.local:8443/`.

At **Setup**:

1. Enter the private installer **Setup code**.
2. Enter **Administrator password** and **Confirm password**, using at least
   12 characters. Select **Create account** once.
3. On login, enter **Password** and select **Sign in**.
4. Expect **Applications**, initially empty on a clean installation.

An initialized installation opens login instead of offering another account.
Trust alone does not create an administrator. Each additional HTTPS device needs
its own CA trust step; Mac trust is not shared automatically.

## 4. Check the installed network configuration

Select **Network** in the sidebar. Record the profile, interface/subnet and
management URL. Wait for **State: ready.** and
**Gateway policy: Confirmed by gateway.** Saved settings alone do not prove gateway
application. Record the original **Management networks** and **Application
networks** before editing; both default to the selected LAN. Host publication
does not prove that every client can reach an address.

## 5. Obtain an image and deploy through the UI

No image build is needed. Copy these public Docker Hub references directly into
the UI. The [upstream unprivileged NGINX image](https://github.com/nginx/docker-nginx-unprivileged)
listens on port **8080** by default. Both variants serve the NGINX welcome page.

| Purpose | Image reference | Port | Readiness path |
| --- | --- | --- | --- |
| Initial | `docker.io/nginx/nginx-unprivileged:stable-alpine` | `8080` | `/` |
| Update | `docker.io/nginx/nginx-unprivileged:stable` | `8080` | `/` |

1. Select **Applications → New application**.
2. Enter the initial reference in **Image reference**. Leave the optional registry
   credential unselected. Select **Inspect image**.
3. Confirm Linux ARM64 support and a resolved digest. Select **Next**.
4. Set **Name** to `lan-demo`, **Container port** to `8080` and **Readiness path**
   to `/`. Select **Next**.
5. Leave **Local network (automatic address)** selected and select **Next**.
   No hostname/DNS field needs filling. **Internal** deliberately creates no LAN
   URL; **Public** is not implemented.
6. Leave environment variables and Secret references empty. Select **Next**.
7. Review image, port, readiness and access mode. Select **Deploy** once.
8. Wait for **succeeded**, then open application details. The app URL can remain
   **Preparing** while discovery/certificates catch up. Allow up to three minutes;
   record any error before retrying.
9. Select **Open application**. Expect a real NGINX welcome page at the app's own
   address. Save this URL and the details-page URL containing the application ID.
10. Open **History** and record the successful revision number and frozen
    `...@sha256:...` image. Reload details: expect the same app URL.

The address shape is `https://app-lan-demo-kip-ID.local:8443/`, or the corresponding
HTTP name on port 8080. Management and apps share the cluster behind distinct
routes. A platform login does not authenticate visitors to the deployed app.

## 6. Update, roll back, scale and restart

1. From details select **Update**. Replace **Image reference** with
   `docker.io/nginx/nginx-unprivileged:stable`, retaining replicas/environment.
   Select **Apply update** once and wait for **succeeded**.
2. In **History**, record the new revision/frozen digest. It should differ from
   the Alpine digest. Open the **original app URL** and verify the welcome page.
   Identical page text alone does not establish an image change.
3. On the first successful Alpine revision select **Roll back**. Wait for success.
   The new rollback revision should have the first frozen digest and the same URL.
4. Select **Update**, set **Replicas** to `2`, and apply. Wait for success and two
   ready replicas. Open the original URL.
5. Repeat with `0`: expect **Stopped** and no working application response.
   A gateway error while stopped is expected; management should still work.
6. Repeat with `1`: expect Ready and the original URL working again.
7. Select **Restart** and wait for success. Confirm the same frozen digest/URL;
   restart is a tracked operation, not an image-tag re-resolution.
8. Select **Diagnostics**. Read bounded logs/events and drift. Record problems
   before attempting **Reapply**; inspection does not imply automatic repair.
9. Refresh, sign out and sign back in. Expect the app and history to remain.

Tags move upstream: record the digests actually resolved during this run. Two
replicas on one Pi do not provide availability through host failure.

## 7. Check actionable failures

Keep `lan-demo` running during these intentional negative checks.

1. Start **New application** and inspect
   `docker.io/nginx/nginx-unprivileged:platform-manual-tag-does-not-exist`.
   Expect a specific inspection error and no application creation.
2. Return to Applications. Optionally deploy a separate `lan-negative` with the
   valid Alpine image, port 8080 and readiness `/platform-missing-ready-path`.
   Expect readiness failure rather than success; this can take several minutes.
   Read **Operation events** and **Diagnostics**.
3. Delete only `lan-negative` through its supported failed-first-deployment
   **Delete** action. Preserve its failed operation/history. `lan-demo` should
   continue working.

The automated suite separately covers failed updates, verified restoration and
recovery. This browser check does not reproduce every failure class manually.

## 8. Verify another device and independent access policies

Use another compatible physical LAN device. If unavailable, record **Not run**;
another tab on the same Mac is not another network source.

1. Enroll/trust the public CA on the second device for HTTPS. Open the original
   app URL without signing in to the platform. Expect NGINX.
2. Find both devices' actual IPv4 addresses in their network settings. Record the
   original Network ranges. A one-device range is `ADDRESS/32`, for example
   `192.168.68.243/32`; replace examples with actual addresses.
3. On the administering Mac, open **Network**. Keep **Management networks** at
   the original LAN range. Set **Application networks** to the Mac's `/32` only.
   Select **Save access policies** and wait for gateway confirmation.
4. Expect app access from the Mac, refusal from the second device, and management
   login still reachable from both. The second device need not sign in.
5. Restore original Application networks, save and wait for confirmation. Verify
   app access returns on the second device.
6. Keep application access at the original LAN range. Set **Management networks**
   to the Mac's `/32`, save and wait for confirmation. Expect management refusal
   on the second device while its app access still works. Restore management
   from the Mac and confirm both results again.
7. Attempt a management range that excludes the administering Mac but remains
   inside the installation subnet. Expect a self-lockout error and unchanged
   saved policy. Select **Reload saved policy** to restore the form.

Record guest/VLAN limitations and actual failures. A published host observation
and one working client do not waive this section.

## 9. Verify retention before deletion

Keep the app, original URL and already signed-in browser. These optional operator
actions interrupt service and belong only on the owned test host.

For a **same-version rerun**, reconnect to the Pi and repeat the final installation
command from section 2 with exactly the same installer/version/profile/address.
Do not change versions or use `--renew-setup` after account creation. Expect the
account/session, app/revision/history, URL and CA to remain intact.

For a **reboot**, run on the Pi:

```bash
sudo reboot
```

Expect temporary unavailability and SSH disconnection. Wait for automatic recovery;
open the original management/app URLs without starting services manually. Reload
the existing signed-in page, check the original app/history and verify the CA has
not changed. Record failures before recovery actions. These checks do not establish
cross-version upgrade or backup-restoration support.

## 10. Optional read-only API confirmation

While signed in on the management page, open the browser developer console.
This uses the existing session without copying its cookie or password:

```javascript
const response = await fetch('/api/v1/apps');
console.log(response.status, await response.json());
```

Expect HTTP 200 and `lan-demo` in `items`. The same pattern with
`/api/v1/apps/APP_ID/revisions` verifies history; substitute the actual ID from the
saved details URL. Full API examples are in the [API reference](../../docs/user/api-reference.md).

## 11. Delete the owned app and verify retained history

1. Save details/operation URLs, original app URL and successful revision digests.
   Restore original Network policies before cleanup.
2. On `lan-demo` details select **Delete**, accept the confirmation naming this
   application, and wait for **succeeded**.
3. Expect it absent from active Applications. Reopen its old URL: it must no longer
   serve NGINX. Discovery/cache withdrawal is asynchronous; a cached DNS answer
   is not evidence that the deleted app still serves traffic.
4. Reopen the saved details URL and **History**, or the saved operation URL.
   Deleted app metadata/history are retained.
5. Confirm platform sign-in and unrelated apps still work. No platform uninstall,
   administrator removal, CA reset or shared Avahi removal is required.

## 12. Record and review

The table is a template for a new run. The completed v0.1.15 acceptance is in the
[dated administrator record](../experiments/2026-12-08-home-onboarding-acceptance.md);
blank cells here are not outstanding project tasks.

| Check | Pass / Fail / Not run | Evidence / error |
| --- | --- | --- |
| First fresh installation, if applicable | | |
| Trust, setup or existing-account sign-in | | |
| Network ready and gateway confirmation | | |
| Public image inspection and UI deployment | | |
| Actual app response and stable original URL | | |
| Update/rollback frozen digests, scale 2/0/1 and restart | | |
| Diagnostics and intentional failure | | |
| Independent device and access policies | | |
| Same-version rerun / automatic reboot recovery | | |
| Optional API confirmation | | |
| Deletion, retained history and unrelated-state preservation | | |

Attach release/source, profile, client versions, image digests, original URL and
sanitized errors. Retain the failed first observation even if a retry succeeds.
[Issue #16](https://github.com/piotrek1459/k8s-internal-platform/issues/16) records
completed native acceptance and the administrator's overall manual confirmation
on 2026-12-08. The original M0–M4 baseline and additional LAN follow-up are complete
for that scope. Application storage, physical recovery, distribution and public
exposure have separate acceptance criteria.

Fault injection and native recovery commands remain in the separate
[operator runbook](native-acceptance.md).
