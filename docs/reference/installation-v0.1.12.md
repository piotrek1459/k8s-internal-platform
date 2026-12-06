> Historical v0.1.12 operator procedure. New home profiles use the current installation and browser walkthrough. This record does not describe the new profile flags.

# Linux installation

The examples below use `v0.1.12`. Select a version available through the
[manual release workflow](../../release/README.md). The downloaded guide contains
commands rendered for its selected release version.

The initial release targets a dedicated, single-node Linux host: Raspberry Pi 5
with 8 GB RAM and 64-bit Raspberry Pi OS, or an AMD64 Linux server with systemd.
The platform and its managed applications run in the same K3s cluster. The
installer provisions K3s, imports native OCI images and installs the platform
chart. Docker, Go and Node.js are not required on the target host.

Published `v0.1.7` passed reference-Pi fresh installation, core lifecycle,
diagnostics/drift repair, physical Secret cleanup and retry across broker
replacement, same-version reinstall and reboot. The original v0.1.7 administrator/
session/app/history/PVC identity and real HTTP remained unchanged. The
[native report](../../tests/experiments/2026-11-23-v0.1.7-native.md) records exact evidence.
The preceding v0.1.5 cleanup failures were corrected in v0.1.6 and verified in
v0.1.7; v0.1.6 itself was not run natively. Cross-version upgrades, public HTTPS,
application volumes and verified backup restoration remain outside this installer.
The reference test reset archived only verified owned test state; it was not an
upgrade or restoration test.
The [implementation status](../status.md) records the remaining boundaries. Existing
unrelated K3s installations are refused; this installer is for a dedicated host.

Published v0.1.12 passed fresh installation, all applicable successful preflight
variants, normally trusted LAN browser/API workflows, omitted-resource defaults,
repeated rollout continuity, steady load and unhealthy-update restoration.
Original identities, sessions, data/configuration hashes and actual HTTPS survived
same-version rerun and automatic host-reboot recovery. The [native report](../../tests/experiments/2026-11-27-v0.1.12-native.md)
retains exact release/source/digest identities and raw results.
The [v0.1.11 report](../../tests/experiments/2026-11-27-v0.1.11-native.md) retains its
failed rollout trace; the [controlled study](../../tests/experiments/2026-11-27-rollout-routing.md)
records the source correction. The preceding [v0.1.10 report](../../tests/experiments/2026-11-25-v0.1.10-native.md)
retains the native forced-restoration/disclosure matrix and earlier observations.

For a complete Mac/Pi procedure with image references, UI/API lifecycle, LAN HTTPS,
recovery and cleanup, follow the [manual E2E walkthrough](../../tests/manual/README.md).

## 1. Prepare the host

A 64-bit OS, systemd, enabled memory cgroups, at least 2 GiB RAM and 6 GiB free
space under `/var/lib` are required. The reference Pi has 32 GB microSD storage;
adequate free space must remain available for images, SQLite and K3s. An SSD is
preferable for sustained database use. Internet access is needed for GitHub
release assets, the pinned K3s distribution, Helm and K3s system images.

On Raspberry Pi OS:

```bash
uname -m                         # aarch64
cat /proc/1/comm                  # systemd
free -h
df -h /var/lib
```

If the installer reports missing memory cgroups, an explicit preparation step is
available after the installer has been downloaded and verified:

```bash
sudo bash install.sh --version v0.1.12 --prepare-host
# Exit status 20 means that the boot file was prepared and a reboot is required.
sudo reboot
# Reconnect over SSH, then rerun --check and the normal installation.
```

On Raspberry Pi OS, this backs up the existing boot command line, removes an
explicit `cgroup_disable=memory` argument if present, and appends
`cgroup_memory=1 cgroup_enable=memory` on the existing single line. A malformed
multiline file is refused. The active controller is checked after reboot; a
firmware-injected disable argument in `/proc/cmdline` alone is not the acceptance
signal. The [K3s Raspberry Pi requirements](https://docs.k3s.io/installation/requirements?os=pi)
describe these kernel settings. `--check` is always read-only and cannot be
combined with `--prepare-host`. The installer never reboots automatically.

## 2. Download and inspect the installer

Run on the Pi/server as the normal SSH user:

```bash
mkdir -p ~/platform-v0.1.12
cd ~/platform-v0.1.12
curl --proto '=https' --tlsv1.2 -fLO https://github.com/piotrek1459/k8s-internal-platform/releases/download/v0.1.12/install.sh
curl --proto '=https' --tlsv1.2 -fLO https://github.com/piotrek1459/k8s-internal-platform/releases/download/v0.1.12/SHA256SUMS
awk '$2 == "install.sh"' SHA256SUMS | sha256sum -c -
less install.sh
sudo bash install.sh --version v0.1.12 --check
```

The checksum detects a damaged download. Both files are obtained from the same
GitHub release; this is not an independent signature or offline trust root.
`--check` performs read-only host checks without installation or downloads.

## 3. Install

```bash
sudo bash install.sh --version v0.1.12
```

The architecture is detected automatically. The matching bundle is downloaded and
verified before installation. It contains the platform OCI image, three demo OCI
images, the platform chart, application namespace configuration and compatibility
metadata. Images are imported into K3s containerd and referenced by digest; no
registry account is required. The broker uses `imagePullPolicy: Never` for its
bundled image. Traefik and ServiceLB are disabled; the management Service is
ClusterIP. K3s Secret encryption is enabled, and the kubeconfig has mode `0600`.

Important locations:

| Location | Purpose |
| --- | --- |
| `/etc/k8s-internal-platform/owner` | Installer ownership marker. |
| `/etc/k8s-internal-platform/release.env` | Installed version, pins and demo digest references; mode `0600`. |
| `/usr/local/lib/k8s-internal-platform/` | Pinned Helm and installer-owned K3s kubectl/ctr aliases. |
| `/etc/rancher/k3s/config.yaml` | K3s configuration. |
| `/etc/rancher/k3s/k3s.yaml` | Root-readable cluster credentials. |
| Platform PVC | SQLite metadata, accounts, sessions and operation history. |

Same-version reruns preserve the account and application history. An installation
with another recorded platform version is refused. Failed partial installations
retain their ownership marker for diagnosis and a same-version retry. No automatic
uninstall, host reset or application-data deletion is performed.

A bundle downloaded separately can be used with:

```bash
sudo bash install.sh --version v0.1.12 \
  --bundle platform-v0.1.12-linux-arm64.tar.gz --checksum SHA256SUMS
```

Use `linux-amd64` on AMD64. This option still downloads K3s and Helm as needed;
it is not an air-gapped installer.

## 4. Open the UI over SSH

Define the installer-owned Kubernetes command in each Pi/server shell:

```bash
pkubectl() {
  sudo /usr/local/lib/k8s-internal-platform/kubectl \
    --kubeconfig /etc/rancher/k3s/k3s.yaml "$@"
}
```

Keep this command running on the Pi/server:

```bash
pkubectl -n platform-system port-forward --address 127.0.0.1 service/platform 8080:80
```

In another terminal on the workstation, substitute the actual SSH destination:

```bash
ssh -N -L 8080:127.0.0.1:8080 USER@PI_HOST
```

The two foreground commands can alternatively be combined from the workstation:

```bash
ssh -t -L 127.0.0.1:8080:127.0.0.1:8080 USER@PI_HOST \
  'sudo /usr/local/lib/k8s-internal-platform/kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n platform-system port-forward --address 127.0.0.1 service/platform 8080:80'
```

Keep the SSH command running while using the UI. This one-command access path
was verified against the reference Pi after its reboot.

Open **http://127.0.0.1:8080/setup** locally. Retrieve the bootstrap token privately
on the Pi/server:

```bash
pkubectl -n platform-system logs deployment/platform | grep -A 3 'Bootstrap token'
```

The bootstrap token is used once to create the administrator. Subsequent sign-in
uses the chosen password at `/login`. Do not publish the token, logs containing
it, passwords or the kubeconfig. If an unused token expires, restart the broker
Pod and read the current Pod's logs before retrying setup.

Health and system information can be inspected through the SSH tunnel:

```bash
curl -fsS http://127.0.0.1:8080/readyz
```

The `/api/v1/system` endpoint requires an authenticated session; authentication
and all mutation headers are documented in the [API guide](../user/api-reference.md).

## Optional private LAN HTTPS

After SSH bootstrap, v0.1.8 or a later release can enable a private
management/application listener with `--lan-config FILE`. Follow the [LAN guide](../private-lan.md) for the
existing TLS Secret, Python 3/OpenSSL prerequisites, explicit address/source CIDRs,
local DNS, client trust and same-version configuration retention. Public routing
remains disabled. Secure-cookie installations preserve TLS through the documented
SSH fallback rather than signing in through a plain-HTTP forward.

## 5. Deploy the bundled demo

Read the exact demo image reference on the server:

```bash
sudo awk -F= '$1 == "DEMO_V1_IMAGE" {print $2}' /etc/k8s-internal-platform/release.env
```

The bundled canonical name is local-only and has no registry endpoint. The
current UI wizard requires successful registry inspection, so the bundled demo
must be created through the [API walkthrough](../user/api-reference.md), using the
`DEMO_V1_IMAGE` value as `image`. Set the HTTP profile, port `8080`, readiness path
`/readyz`, one replica and Internal exposure. A digest-pinned request bypasses
registry resolution; the imported image is already available on the node.

For UI deployment, supply an image available in a reachable public registry and
built for the host architecture. The HTTP profile keeps the root filesystem
read-only and supplies writable, Pod-local `/tmp` storage through application
chart `0.1.1` and retained in published chart `0.1.3`. The temporary volume has a `64Mi` size limit and is discarded with
the Pod; it is not persistent application storage. Unprivileged Nginx on port
`8080` with readiness path `/` is the reference compatibility check. Inspect
the image, select its actual container port and readiness path, then deploy with
Internal exposure. Public image availability
and public application exposure are separate settings. Operation success and an
actual HTTP response must both be verified.

Find the application's Service and forward it on the server:

```bash
pkubectl -n platform-apps get services
pkubectl -n platform-apps port-forward --address 127.0.0.1 service/APP_SERVICE 8081:80
```

Add a second workstation tunnel, then open the application:

```bash
ssh -N -L 8081:127.0.0.1:8081 USER@PI_HOST
curl -fsS http://127.0.0.1:8081/version
```

Use `DEMO_V2_IMAGE` for a healthy update. The v3 image deliberately fails readiness
and is reserved for failure tests. A failed update attempts to restore the
previous successful snapshot. Its operation remains failed; the mutation lock is
released only after release identity and live resources have been verified.
Unresolved restoration remains `needs_attention`.

Public applications require a reachable registry and an image built for the
host architecture. Public domain routing is a separate planned capability.
The [UI guide](../user/README.md) and [API guide](../user/api-reference.md) describe the
application lifecycle; their `platform.sh` commands apply to local k3d development
rather than native host installation.

## 6. Validate the reference Pi

Record the host model, OS, architecture, free space and installed pins. Confirm
setup, a v1 deployment, v2 update, scale 2/0/1, rollback, deletion and retained
history. Reboot the host and confirm that K3s, the broker, login and a retained
application recover. Results must identify the release and host; the disposable k3d suite does not
substitute for native installation or reboot evidence.

For diagnosis:

```bash
sudo systemctl status k3s --no-pager
pkubectl get nodes
pkubectl -n platform-system get pods,pvc
pkubectl -n platform-system logs deployment/platform
pkubectl -n platform-apps get deployments,pods,services
```

Logs can contain a setup token before administrator creation. Review and redact
locally before sharing. Recovery, backup and removal procedures must be reviewed
before retaining valuable application data on this platform.
