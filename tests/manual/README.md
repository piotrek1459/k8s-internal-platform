# Browser walkthrough: installation to a working LAN application

This is the functional walkthrough for releases built from the home-network
onboarding source. The feature still requires published-release Pi/Mac acceptance.
Published v0.1.12 uses the [historical operator procedure](operator-v0.1.12.md).
No human timing or usability result is inferred from automated browser tests.

## 1. Install once

On the Pi, follow the [installation guide](../../docs/installation.md) and select
`home-http` or `home-https`. Keep the printed browser address and setup code private.
No router forwarding, domain purchase or per-app DNS command is required.

On the Mac, open that address. For HTTPS, finish **Connect this device** first:
compare the CA fingerprint with the trusted installer output, download/import the
public CA, enable SSL trust and select **Test secure connection**. Continue only
after verification succeeds. Each additional HTTPS client needs its own trust step.

## 2. Create the administrator and sign in

1. On **Setup**, enter the installer **Setup code**.
2. Enter and confirm a password of at least 12 characters. Select **Create account**.
3. Sign in with that password. The code cannot create a second administrator.
4. Open **Network**. Confirm the selected interface/subnet and profile. The host
   integration should be ready and its policy confirmed by the gateway. HTTP
   displays its unencrypted-connection consequence.

If setup is already complete, sign in. An expired unused code can be renewed with
the documented same-version installer flag; an existing account is never reset.

## 3. Deploy a public reference image

The example is the [upstream unprivileged NGINX image](https://github.com/nginx/docker-nginx-unprivileged),
whose default listener is port 8080. No local image build or registry account is
required. Docker Hub image references are copied directly into the UI; Docker
is not installed on the Pi. Tags are inspected and frozen to a digest at deployment.

1. Select **New application**.
2. Paste `docker.io/nginx/nginx-unprivileged:stable-alpine` into **Image reference**.
3. Select **Inspect image**. Check ARM64 support and continue with **Next**.
4. Set **Name** to `lan-demo`, **Container port** to `8080`, and **Readiness path**
   to `/`. Leave one replica. Select **Next**.
5. Leave **Local network** selected. The platform assigns the address; no hostname
   field or DNS step is needed. **Internal** is available for backends that should
   have no LAN route. Continue without environment or Secret changes.
6. Review the image, port, readiness and access mode. Select **Deploy** once.
7. Wait for the operation to succeed. Open its application details. The app URL
   remains **Preparing** until discovery and gateway/certificate acknowledgement
   complete; this may take a few minutes.
8. Select **Open application**. The NGINX welcome page should appear. Record the
   exact URL and image digest. Reload the details page and confirm the same URL.
9. Open the same URL on a second compatible, permitted LAN device. HTTPS requires
   trusting the same public CA there first. App visitors do not need a platform
   account; the deployed application controls its own authentication.

Expected shape: `http://app-lan-demo-kip-ID.local:8080/` or
`https://app-lan-demo-kip-ID.local:8443/`. Installation-specific names are flat
`.local` names. Both the management service and app run in the same K3s cluster,
behind separate host routes. The management account/session is not an app login.

## 4. Update, roll back, scale and restart

1. On application details, select **Update**. Replace the image with
   `docker.io/nginx/nginx-unprivileged:stable`, retaining port `8080` and readiness
   `/`. Select **Apply update** and wait for success. Confirm a new revision and
   frozen digest; open the original app URL again. Both images serve the same
   default welcome page, so page text alone does not establish an image change.
2. Select **History**. On the earlier successful Alpine revision, select
   **Roll back**. Wait for success and confirm that the original URL still works.
3. Select **Update**, set **Replicas** to `2`, and apply. The details should report
   two ready replicas. Return to one replica afterward. Replicas on a single Pi
   do not protect against host failure.
4. Select **Restart**. Wait for completion, reopen the original URL and confirm
   that a new operation/revision is recorded.
5. Select **Diagnostics**. Read bounded logs/events and inspect drift. A workload
   failure should be investigated here rather than resolved by repeated Deploy clicks.

## 5. Check access policies

Open **Network**. Management and application networks are edited independently.
The default is the selected LAN. Only canonical IPv4 CIDRs within that LAN are
accepted. An update that excludes the current administrator is refused. A saved
policy takes effect after the gateway confirms its version; **saved** and
**applied** are different states.

For this basic walkthrough, keep the defaults. Controlled allowed/excluded-device
checks belong to the separate [native acceptance runbook](native-acceptance.md).
Devices on guest Wi-Fi or another VLAN may not support link-local discovery.
A **published** host observation does not prove that every client can reach it.

## 6. Delete the demonstration application

On details, select **Delete**, confirm, and wait for success. Confirm that it is
absent from the active list and that the old URL no longer serves the app.
Tracked route/discovery removal is asynchronous; client DNS caches may briefly
retain the old address, but the removed application must not serve traffic.
History remains retained for diagnosis. Deleting an app does not uninstall the
platform or remove its administrator account.

## Record actual outcomes

Record the release/source, profile, Pi OS/architecture, Mac/browser, selected
subnet, app image digests, original URL and each pass/failure. Do not record setup
codes, passwords, cookies or private keys. Record a failure before attempting a
fix; an unperformed or failed step is not a pass. Reinstall/reboot, certificate
renewal, ownership attacks and cleanup use the [operator runbook](native-acceptance.md).
Public internet exposure, app data volumes, backup restoration and upgrades have
separate implementation/acceptance gates.
