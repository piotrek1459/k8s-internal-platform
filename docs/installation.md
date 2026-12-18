# Linux installation

The examples below use `v0.2.11`. The downloaded guide renders its selected
release version; native evidence remains pinned to the version actually tested.

The [v0.1.15 native record](../tests/experiments/2026-12-07-v0.1.15-home-native.md)
accepts first-attempt fresh HTTP/HTTPS installation, browser lifecycle and
same-version/reboot retention on the reference Pi/Mac. The published installer
creates CNI ownership configuration before K3s starts. No pre-created snippet,
source helper or retry was used. The remaining manual checklist was accepted in
[the 2026-12-08 administrator record](../tests/experiments/2026-12-08-home-onboarding-acceptance.md).
The separate [upgrade/recovery transaction](user/platform-upgrades.md) includes
the v0.2.5 import correction and passed native upgrade and pre-commit recovery.
The [v0.2.6 attempt](../tests/experiments/2026-12-17-v0.2.6-native.md)
stopped during preparation with older bundled apps. The
[v0.2.7 installer](../tests/experiments/2026-12-17-v0.2.7-native.md)
preserved those apps and completed the token migration from v0.2.5. Ordinary
installation still refuses a different installed version.

The [v0.2.8 release checks](../tests/experiments/2026-12-17-v0.2.8-validation.md)
verified both bundles and assessed the v0.2.7 Pi without replacing it. The
[private deployment example](../examples/private-ci/README.md) can run against
an existing installation with machine tokens. Using the example on v0.2.7
requires no platform upgrade. The subsequent [v0.2.9 upgrade](../tests/experiments/2026-12-17-v0.2.9-native.md)
preserved both apps and the private CA. Signed-in administrators can inspect
[broker metrics](../observability/README.md) on the management origin.
[v0.2.10](../tests/experiments/2026-12-17-v0.2.10-native.md) adds maintenance
checks for optional monitoring resources. A default installation still has
no monitoring workloads or monitoring volumes. The [v0.2.11 installer](../tests/experiments/2026-12-18-v0.2.11-native.md)
adds `platform-maintenance monitoring`. Complete platform setup before
following the [opt-in monitoring guide](../observability/private-profile.md).
The first activation requires separate image downloads and a capacity check.
Native installation on a clean AMD64 server remains [deferred](../tests/manual/final-validation.md).

A dedicated single-node Linux host is required: Raspberry Pi 5 with 8 GB RAM and
64-bit Raspberry Pi OS, or a supported systemd Linux server. The platform and
applications share one K3s cluster. Docker, Go and Node.js are not needed on the
host. Existing unrelated K3s installations and implicit cross-version replacement are refused.

## Prepare and download — on the Pi/server

Enable SSH for installation, connect to the host, and ensure at least 2 GiB RAM
and 6 GiB free under `/var/lib`. Reserve the selected LAN address in the router;
profile/address migration is not supported. Home profiles require an actual
private IPv4 LAN, compatible mDNS clients and multicast on that local link.

```bash
sudo apt-get update
sudo apt-get install -y curl ca-certificates python3 openssl iproute2 less
mkdir -p ~/platform-install
cd ~/platform-install
curl --proto '=https' --tlsv1.2 -fLO https://github.com/piotrek1459/k8s-internal-platform/releases/download/v0.2.11/install.sh
curl --proto '=https' --tlsv1.2 -fLO https://github.com/piotrek1459/k8s-internal-platform/releases/download/v0.2.11/SHA256SUMS
awk '$2 == "install.sh"' SHA256SUMS | sha256sum -c -
less install.sh
```

Checksums detect damaged downloads; files from the same release are not an
independent signature. The installer downloads pinned K3s/Helm, native OCI images
and the chart. Home access also pulls the pinned Traefik image and installs
`avahi-daemon`/`python3-dbus` from the OS repositories if missing. Internet access
is required for these dependencies; a predownloaded bundle is not an air-gap mode.

For an existing installation, the target release also provides a
[read-only upgrade assessment](user/platform-upgrades.md) using an already
downloaded bundle. This is separate from `--check`. The explicit upgrade
transaction is the only supported way to replace a different installed version.
The transition from six migrations to the token table requires the exact
published v0.2.5 source. Earlier installations cannot skip that prerequisite.

For [machine tokens](user/machine-tokens.md), use trusted `home-https` or
`ssh-only` with a protected tunnel. The `home-http` profile disables token
issuance and bearer access. The administrator can still list and revoke tokens.

## Choose access and install

| Profile | Browser address | Device preparation |
| --- | --- | --- |
| `home-http` | Printed private IP, normally `http://192.168.68.227:8080/` | Immediate access; passwords and sessions are unencrypted on the permitted LAN. |
| `home-https` | Printed `https://platform-kip-ID.local:8443/` | Managed private CA/certificates; trust the public CA once on each client. |
| `ssh-only` | Loopback through SSH | Recovery/development option; no LAN listener. |

For immediate access on a trusted home LAN:

```bash
sudo bash install.sh --version v0.2.11 --profile home-http --check
sudo bash install.sh --version v0.2.11 --profile home-http
```

For encrypted administration and apps, substitute `home-https` in both commands.
An interactive installation offers these choices; HTTP is recommended on a Pi
with the plaintext consequence shown. Noninteractive installation requires an
explicit profile. `--check` does not install dependencies or change host files.

If multiple private interfaces/addresses exist, select them explicitly. The real
interface prefix is used; `/24` is not assumed. Ports already in use are refused.

```bash
sudo bash install.sh --version v0.2.11 --profile home-http \
  --interface eth0 --bind-address 192.168.68.227 --port 8080 \
  --management-cidrs 192.168.68.0/24 --application-cidrs 192.168.68.0/24
```

CIDR flags take comma-separated canonical IPv4 ranges inside the selected LAN.
By default both policies permit that LAN. A subnet overlapping K3s Pod/Service
networks is refused. No public/wildcard/IPv6 HTTP listener, router forwarding or DNS
service configuration is created. Guest isolation and routed VLANs may prevent
mDNS access even when devices share an SSID.

On an active NetworkManager host, the installer creates the owned
`/etc/NetworkManager/conf.d/90-k8s-internal-platform.conf` with `managed=0` only
for `cni0`, `flannel.*` and `veth*`, then reloads configuration before K3s starts.
Physical Ethernet/Wi-Fi profiles are unchanged. Preflight checks ownership/conflicts
without writing; foreign, symlinked or writable configuration is refused. No
NetworkManager restart or blanket firewall reset is used. See the
[implementation boundary](home-network.md#host-network-ownership). Published
v0.1.15 passed first-attempt native installation and reboot ownership checks.

On a Pi missing memory cgroups, the installer refuses before installation and
identifies the boot configuration. Rerun the same command with `--prepare-host`
to authorize its narrowly scoped cgroup edit, reboot as instructed, then rerun
preflight and installation. Existing enabled parameters are retained.

## Open the printed address — on the Mac/client

On macOS, allow the browser's **Local Network** access. For Chrome, this is in
**System Settings → Privacy & Security → Local Network → Google Chrome**. After
enabling it, fully quit and reopen Chrome if a previous attempt returned
`ERR_ADDRESS_UNREACHABLE`. This is separate from trusting the HTTPS certificate.

For HTTP, open the printed IP URL directly. For HTTPS, open the printed
`http://PI_IP:8080/connect` page. Compare its public CA fingerprint with the
trusted installer terminal output. Download the CA and follow **Connect this
device**; on a Mac this uses Keychain Access and explicit SSL trust. Select
**Test secure connection**, then **Continue to platform**. No warning bypass is
required. The enrollment listener accepts public connection assets only.

At **Setup**, enter the installer setup code, choose a password and create the
administrator. Then sign in. The code is single-use and expires one hour after
issuance. It is printed only to an interactive terminal; redirected/CI output
contains the protected file path rather than the code. The root-only file is
`/etc/k8s-internal-platform/setup.json`; treat its contents as a credential.

For an expired unused code, repeat the same installation command with
`--renew-setup`. Renewal is refused once an administrator exists. Password recovery
is a separate capability; reinstalling never resets an existing account.

Continue with the [browser walkthrough](../tests/manual/README.md). Routine app
management requires no SSH tunnel, hosts-file edit, certificate generation or
Kubernetes command. Public internet application access remains separate work;
management remains private when public app routes are added in the future.

## Retention and recovery

Same-version reruns retain installation/CA/name identity, the account, policy and
application history. The agent starts at boot and renews exact owned HTTPS names
from the same host CA. Gateway acknowledgement is asynchronous; app links remain
**Preparing** while certificates/configuration propagate. Workload readiness and
client reachability are separate observations.

| Location | Ownership/purpose |
| --- | --- |
| `/etc/k8s-internal-platform/home.json` | Installer-owned profile/address identity. |
| `/etc/k8s-internal-platform/setup.json` | Root-only expiring setup credential. |
| `/etc/k8s-internal-platform/pki/` | Host CA, readable only by root/the dedicated agent; never broker-readable. |
| `/etc/k8s-internal-platform/network-agent.kubeconfig` | Dedicated agent credential with bounded Kubernetes permissions. |
| `/usr/local/lib/k8s-internal-platform/` | Reviewed host helper and pinned owned tools. |
| `/etc/NetworkManager/conf.d/90-k8s-internal-platform.conf` | Installer-owned CNI interface exclusion on active NetworkManager hosts. |
| `platform-network.service` | Unprivileged discovery/certificate reconciliation. |
| Platform PVC | SQLite metadata, accounts, sessions, machine-token hashes and scopes, revisions and history. |

Existing home profile/interface/address migration and conversion from an installed
SSH/supplied-certificate profile are refused. Independent access policies can be
changed in **Network**, with version guards and self-lockout refusal. An interrupted
same-version installation can be retried; no automatic reset or data deletion occurs.

`--lan-config FILE` retains the explicit supplied-certificate operator mode; it is
mutually exclusive with home options. Its [technical guide](private-lan.md) and the
[SSH-only procedure](reference/installation-v0.1.12.md#4-open-the-ui-over-ssh) remain
available. A failed home agent does not downgrade HTTPS. Operator diagnostics,
native checks and owned cleanup are in the [acceptance runbook](../tests/manual/native-acceptance.md).

## Backup and recovery extension

Releases containing M5 C install the root-only `platform-maintenance` command
and systemd interruption guards. See the [backup/restore guide](user/backup-restore.md)
for supported same-version recovery, encryption and replacement-storage gates.
Published v0.1.17 predates this tool. Published v0.1.18 installs it successfully,
but its [native backup preflight refused](../tests/experiments/2026-12-12-v0.1.18-native.md)
normal runtime/socket and volume-directory metadata. Published v0.1.19 corrects
that handling and passed [native backup, interruption/reboot/resume and verified
off-device copying](../tests/experiments/2026-12-13-v0.1.19-native.md).
Physical replacement-storage restore and final manual acceptance remain pending.
