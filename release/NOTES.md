Kubernetes internal application platform.

The platform and managed applications share one single-node K3s cluster. The
release includes a Go broker with an embedded Svelte UI, a durable SQLite queue,
digest-pinned application deployment, update, scaling, restart, rollback,
configuration Secrets and private registry authentication stored in Kubernetes.

Signed-in administrators can inspect `/metrics` on the management origin.
The endpoint exposes API latency, operation duration and current work in
Prometheus text format. Histogram counts reset on broker restart. Deployment
tokens cannot read this endpoint. Monitoring remains disabled by default.

After platform setup, `sudo platform-maintenance monitoring enable` provisions
private Prometheus, Grafana, Loki and Alloy. Activation needs registry access,
at least 2 GiB available memory and 8 GiB available local storage. The
installation guide links to the private Grafana login and forwarding procedure.
The dashboard includes aggregate API, deployment and host measurements,
three alert rules and filtered operation summaries. No LAN or public route is
created. Explicit removal erases both monitoring stores. Backup and upgrade
refuse unrecognized resources and incomplete profile changes.

The **Machine tokens** page provides per-application read or deploy access through the
private automation API. Administrator sessions issue expiring credentials and
revoke them independently. A deploy token can replace code within the bound
image repository, which gives that code access to the application's data and
Secrets. The raw credential is shown once. Home HTTP disables issuance and
bearer access. The release asset `INSTALL.md` links to the versioned machine-token
guide, including a deployment and polling example.

Home installation supports `home-http`, `home-https` and `ssh-only` profiles.
Home apps receive automatic local addresses. HTTPS includes an installation CA,
exact-name certificates/renewal and guided per-device trust. Protected expiring
setup codes are delivered through the installer; ordinary logs never receive
home codes. Management and application source policies are independent. The
source/native acceptance boundary remains in `docs/status.md`; published
v0.1.12 evidence predates this onboarding feature.

Home provisioning waits for the single managed node's Pod CIDR before deriving
its reserved bridge address. On active NetworkManager hosts, the installer
also reserves `cni0`, `flannel.*` and `veth*` for CNI through an owned device
configuration before K3s starts. It reloads configuration without restarting
NetworkManager or modifying physical Ethernet/Wi-Fi profiles. Read-only preflight
refuses foreign, symlinked or writable configuration.

Native v0.1.14 exposed NetworkManager detaching a provisioner veth from its bridge,
causing its first fresh HTTP installation to fail. Conditional browser, renewal,
discovery and retention checks used a separate source host prerequisite. Published
v0.1.15 subsequently passed both fresh profiles with that configuration absent
before preflight/installation. Normal Mac browser workflows and same-version/reboot
retention passed; the installer created the prerequisite itself. The initial
v0.1.14 failure remains historical evidence. The administrator accepted the
remaining manual checklist on 2026-12-08, completing the recorded LAN/UX follow-up.
That overall confirmation is distinguished from automated/native evidence; no
human timing or comparative usability result is claimed. Full M7 remains partial.

Download `install.sh`, `SHA256SUMS` and `INSTALL.md` to begin. Native OCI bundles
are provided for dedicated ARM64/AMD64 Linux/systemd hosts. Docker, Go, Node.js
and registry accounts are not required on the target. K3s/Helm are pinned and
`release.json` records source, architecture, image digests and state/execution
compatibility fingerprints. Successful installations retain that metadata
privately. `--check-upgrade` assesses an already downloaded target bundle against
an owned installation without changing it. The checker recognizes the managed
home profile's root:kip-network `0750` directory and `0640` configuration while
retaining rejection of writable/public state and unexpected ownership.
Ordinary cross-version installation remains refused after a compatible report. Protocol-capable targets
provide a separate explicit transaction with writer fencing, a verified cold
snapshot, an independently verified encrypted off-device copy, held target
verification and actual state-restoring recovery. `upgrade-verify.py` is a
checksummed standalone release asset. Recovery preparation now exports older
bundled demo digests from the K3s containerd cache. Keep those images available
until preparation finishes. Missing local content stops the transaction before
writer shutdown. M6 B/C public publication and internet attachment remain
deferred.

The token table requires the exact published v0.2.5 source for the six-to-seven
migration transition. Older six-migration installations require a separately
verified upgrade to v0.2.5 first. The held target must contain an empty token
table with the reviewed schema and retain the prior data. A pre-commit failure
restores the original database. The upgrade guide linked from `INSTALL.md`
describes the supported release pairs and recovery steps.

Raspberry Pi memory-cgroup preparation is available through the explicit
`--prepare-host` option. The boot configuration is backed up and a manual reboot
is required; normal host checks remain read-only. Reference-host installation
results and remaining acceptance boundaries are recorded in `docs/status.md`.

Status responses use camelCase, setup navigation detects a fresh installation,
errors preserve the server message and creation submits selected Secret versions.
Restart replaces Pods while retaining the image digest. Execution snapshots record
chart and values identity. Failed updates attempt verified restoration before
unlocking; ambiguous state remains `needs_attention` and permits a recovery retry.
Restoration now clears failed-candidate fields and verifies the full managed
resource set, including absence of an Internal application's route. Guarded retry
restores the successful predecessor without re-executing an already failed
candidate. Access-mode and LAN hostname changes use tracked revisions; failed
transitions retain their lock until the previous state is verified. Pending Helm
records and foreign ownership remain protected.
A different historical chart artifact is refused rather than silently substituted.

A blocked first deployment without a successful predecessor supports explicit
tracked removal while retaining its failed operation and frozen history.
Application details provide bounded, ownership-checked logs and Kubernetes events,
with managed-Secret masking and escaped browser text. Read-only drift inspection
reports owned workload/route field paths without values or automatic correction.
Explicit Reapply repairs owned ClusterIP Service port lists under UID and resource
version guards while preserving identity/address. Pending transactions and foreign
ownership remain blocked; ownership checks also cover restoration and uninstall.
Diagnostic redaction and retention limits are documented in the API guide.
Upstream Helm/registry/Secret error bodies and dynamic SDK debug arguments are
excluded from broker errors/logs. New failed Helm release descriptions are
sanitized before storage without rewriting historical evidence or removing errors
that earlier versions already stored. Deterministic
external admission/SQLite barriers test four worker crash boundaries, failed
restoration/retry and controlled disclosure paths in disposable clusters; these
fixtures are absent from the released broker image.

Configuration Secret deletion reserves cleanup durably, removes recorded immutable
Kubernetes versions under UID/resource-version and ownership guards, then removes
metadata. Active/rollback/in-flight references remain protected; retained history
of deleted applications no longer blocks cleanup. Partial cleanup remains visible
and retryable across broker replacement, and rejects new versions/references.
The browser provides an explicit Retry deletion action. Credential and Secret
management acceptance covers real browser creation, version selection, invalid
private credentials, kubelet pulls, deletion guards and physical Secret removal.

Application chart `0.1.1` provides a Pod-local `/tmp` emptyDir with a 64Mi
size limit and a filesystem group for non-root image users. This permits common
images such as unprivileged Nginx to create temporary files while the root
filesystem stays read-only. Temporary files are discarded with their Pod.

M5 increment A adds an optional separately managed application PVC, requested
size/mount fields in the wizard, frozen claim identity, zero/one replicas and
Recreate updates. Application deletion retains its volume. Ownership/UID guards,
consumer/controller draining and durable recovery prevent silent storage
replacement. SQLite/upload reference images are included in both native bundles.
Source behavior requires its own published native acceptance; M5 is not complete.
Published v0.1.17 adds retained-volume list/history, guarded exclusive reuse and
confirmed durable erasure. B published native and administrator manual acceptance
passed. C adds root-controlled coordinated backup/restore; its native recovery
acceptance is recorded separately. Requested size is not a hard local-path quota, and image rollback
does not reverse database/file changes.

The installed `platform-maintenance` host command fences new API mutations,
drains accepted work, verifies stopped writers and encrypts host/K3s/volume state
to an age public recipient. Decryption keys stay off the Pi. Same-version restore
requires an unused matching target, verifies staged components before replacement
and revokes imported sessions and machine tokens. A persistent journal blocks unsafe startup after
interruption and provides explicit resume or pre-replacement abort. The restricted
network agent retains its runtime account; no root API or broker host access is
added. The release installer installs age and checksum-covered recovery helpers.
The recovery guide documents the maintenance outage, private transfer and limits.
Source sandbox coverage does not establish physical replacement-storage recovery.

Public HTTPS, physical backup restoration and native token migration
acceptance remain separate work. Home profiles provide installer-managed
LAN administration and app addresses; SSH-only and supplied-certificate modes
remain explicit options. Release publication requires
fast regressions, real-cluster API/browser/private-pull/bundle checks and both
architecture packages. Publication is manual from a selected branch HEAD.
Nightly E2E is scheduled at 02:00 UTC and also supports manual dispatch.

Optional private LAN HTTPS is implemented in this source: explicit private IPv4
binding, source CIDRs, an existing certificate/key Secret, Secure cookies and
configured app URLs. The LAN guide linked from `INSTALL.md` covers DNS, trust,
renewal and the TLS/SSH fallback. The gateway image is pinned and pulled on first
use; it is not in the native OCI bundle. Published v0.1.8 passed reference-Pi
LAN trust/browser/API routing, isolation and reinstall/reboot retention. Published
v0.1.9 additionally passed corrected installer checks and fresh installation,
trusted LAN workflows, same-version retention and reboot. New
release installers require their own native verification.
Application chart 0.1.2 adds the dedicated private class. Existing frozen chart
identities are preserved; historical-chart retrieval and changes to the execution
fingerprint remain unsupported.

Successful read-only installer `--check` now exits 0 while failed preflight retains
its nonzero status. This corrects v0.1.8 returning 1 after printing a successful
host check. The unmodified published v0.1.9 installer passed fresh/installed/LAN/
reinstalled/rebooted preflight checks and the native lifecycle/persistence gate.
The recovery/security and access-transition behavior passed published native
v0.1.10 validation, including failed restoration/verification across replacements,
controlled disclosure failures and retained sessions/identities after reinstall/reboot.
The retained resource-calibration dataset and published v0.1.12 acceptance complete
the original M0–M4 baseline, including measured defaults, Service routing, rollout
continuity, restoration and retention. Earlier failed traces and cause-unconfirmed
browser timeouts remain historical observations. The new home profiles require
their own exact published-asset Pi/Mac acceptance.

Native v0.1.18 backup preflight refused Kine's runtime socket and normal setgid
volume directories before maintenance began. This source excludes only the owned
Kine socket, forbids restoring its reserved path, and preserves setgid/sticky
directory modes while retaining privileged-file and unexpected-special-file
refusals. The expanded recovery sandbox covers these native filesystem conditions.
Published v0.1.19 passed native backup and off-device copy verification. Physical
replacement-storage acceptance remains pending.

## Optional M6 public gateway foundation

The root platform chart adds a disabled-by-default separate public gateway.
It has its own class, service account, read-only RBAC, public TLS reference and
ClusterIP Service. It has no host ports, public listener or internet adapter.
Public application creation remains unsupported; the normal installer does not
enable this foundation. Maintenance verifies the owned resource chain before
including it in a coordinated snapshot. This increment does not establish public
internet acceptance or change the supported upgrade matrix.
