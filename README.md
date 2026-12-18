# Kubernetes internal application platform

A self-hosted application platform built with Go, Kubernetes/K3s, Helm and a
Svelte web interface. The platform and managed applications run in one cluster.
The broker stores application revisions and operations in SQLite on a persistent
volume; application changes are executed by its durable worker.
[Implementation status and next work](docs/status.md) separates verified behavior
from known defects and planned capabilities.

## Install a release on Linux

Release assets are created through **Actions → Release → Run workflow**. Select
`branch` (default `main`) and a version; the selected branch's HEAD is captured,
validated and built before its tag and GitHub release are published. The
[release guide](release/README.md) describes manual publication and the optional
prerelease setting. Normal releases are the default. Published assets
are listed on the [GitHub Releases page](https://github.com/piotrek1459/k8s-internal-platform/releases).

The [installation guide](docs/installation.md) describes ARM64/AMD64 bundles,
the dedicated Linux installer and home HTTP/HTTPS browser access. Source examples
pin v0.2.11. The downloaded guide renders the selected release version.
Home-profile source/native boundaries are recorded in [status](docs/status.md).

Published v0.1.12 passed reference-Pi installation, trusted LAN UI/API, defaults,
lifecycle, repeated rollout continuity, steady load, unhealthy-update restoration
and same-version/reboot retention. Its private controller routes through stable
Kubernetes Service IPs. The [native report](tests/experiments/2026-11-27-v0.1.12-native.md)
retains exact source/image identities, release CI and raw observations.
The [preceding evaluation](tests/experiments/2026-11-26-core-evaluation.md) and
[routing study](tests/experiments/2026-11-27-rollout-routing.md) preserve calibration,
controls and the earlier failed v0.1.11 trace. The [manual E2E walkthrough](tests/manual/README.md)
covers additional LAN onboarding acceptance in [status](docs/status.md). The
original M0–M4 core baseline remains complete.

Home profiles provide automatic app names and installer-managed access; HTTPS
requires one explicit CA trust step per client. See the [browser walkthrough](tests/manual/README.md)
and [home-network architecture](docs/home-network.md). The [supplied-certificate
operator mode](docs/private-lan.md) remains available.
The [source acceptance record](tests/experiments/2026-12-06-home-onboarding-source.md)
records 29 passing E2E cases, including both fresh home profiles.
The [v0.1.15 native report](tests/experiments/2026-12-07-v0.1.15-home-native.md)
accepts first-attempt published HTTP/HTTPS installation on the Pi, both normal Mac
browser workflows, same-version/K3s restart and reboot retention. The installer
created CNI ownership configuration itself; no source host preparation or retry
was used. The earlier failed v0.1.14 attempt remains historical evidence.
The administrator accepted the remaining manual checklist on 2026-12-08;
[the acceptance record](tests/experiments/2026-12-08-home-onboarding-acceptance.md)
distinguishes that report from automated observations. M0–M4 and the additional
LAN follow-up are complete for the recorded scope; full M7 remains partial.
Public hosting, application persistence, verified backup restoration and
cross-version upgrades retain separate acceptance boundaries. Application
storage increment A is accepted through v0.1.16; retained-volume increment B
is published in v0.1.17 and passed [automated native validation](tests/experiments/2026-12-11-v0.1.17-native.md).
Administrator B manual acceptance was reported on 2026-12-12. C source adds an
installed root maintenance command for encrypted coordinated backup and verified
same-version restore. Published v0.1.19 passed [native backup, interruption/reboot
recovery and independently verified off-device copying](tests/experiments/2026-12-13-v0.1.19-native.md).
Its [release verification](tests/experiments/2026-12-13-v0.1.19-publication.md)
records 38 E2E cases with no failures, errors or skips. This corrects the retained
[v0.1.18 backup refusal](tests/experiments/2026-12-12-v0.1.18-native.md).
Physical replacement-storage restore and final manual acceptance remain pending;
the physical rehearsal was deferred to final project validation on 2026-12-13.
Subsequent work may proceed; M5 acceptance remains open. See the
[backup/restore guide](docs/user/backup-restore.md).

[v0.2.8 validation](tests/experiments/2026-12-17-v0.2.8-validation.md) covers
all seven downloads and 43 passing release E2E cases. The [private CI tools](examples/private-ci/README.md)
published an ARM64 demo from a workstation and deployed it over private HTTPS
to the Pi while it ran v0.2.7.

[v0.2.9](tests/experiments/2026-12-17-v0.2.9-native.md) passed 44 release
cases and a reference Pi upgrade from v0.2.7. [M8 A](observability/README.md)
provides administrator-only `GET /metrics` and an opt-in [Linux host sampler](tests/evaluation/README.md#lightweight-host-baseline).
[v0.2.10](tests/experiments/2026-12-17-v0.2.10-native.md) passed 45 release
cases, the [maintenance safeguards](observability/README.md#monitoring-maintenance)
fixtures and an upgrade from v0.2.9 on the reference Pi.
[v0.2.11](tests/experiments/2026-12-18-v0.2.11-native.md) passed 46 release
cases and a Pi upgrade from v0.2.10. The [optional monitoring profile](observability/private-profile.md)
adds private Prometheus, Grafana, Loki and Alloy. Existing installations stay
lightweight until an operator enables monitoring. The [browser walkthrough](tests/manual/m8-monitoring.md)
covers the dashboard and one disposable application.
[Issue #55](https://github.com/piotrek1459/k8s-internal-platform/issues/55)
records all ten M8 criteria as accepted. [M7 evidence](docs/m7-implementation-plan.md#verification-by-increment)
and [issue #44](https://github.com/piotrek1459/k8s-internal-platform/issues/44)
track distribution acceptance. The [final validation checklist](tests/manual/final-validation.md)
retains the clean AMD64 installation, dedicated GitHub runner with GHCR and
M5 physical restore.

The installer provides a [read-only upgrade assessment](docs/user/platform-upgrades.md).
The ordinary installer refuses cross-version replacement. A2 provides an
explicit [upgrade/recovery transaction](docs/user/platform-upgrades.md#supported-transaction-boundary).

Published v0.2.3 passes [asset, release E2E and native read-only assessment
validation](tests/experiments/2026-12-15-v0.2.3-upgrade-assessment.md), accepting
M7 A1 for the recorded reference scope. It corrects the v0.2.2 home-permission
mismatch. The [v0.2.5 upgrade rehearsal](https://github.com/piotrek1459/k8s-internal-platform/issues/44#issuecomment-7786954918)
verified an encrypted off-device recovery copy, restoration of the v0.2.1
source after interruption and a successful upgrade on the reference Pi.
The [v0.2.7 rehearsal](tests/experiments/2026-12-17-v0.2.7-native.md)
verified the next upgrade from v0.2.5. A new replica count accepted after
the coordinator stopped survived resume. Scoped deployment and revocation
also passed on the Pi.

[v0.2.6](tests/experiments/2026-12-17-v0.2.6-native.md) publishes
[machine tokens](docs/user/machine-tokens.md). An administrator
can grant read access or authorize digest updates for one existing application.
Deploying code grants that code access to the application's Secrets and volumes.
Only trusted private HTTPS or a protected loopback connection should be used.
The [source report](tests/experiments/2026-12-16-m7-b-source.md) covers browser
issuance, a K3s deployment, scope enforcement, revocation and migration recovery.
Adding the seventh database migration to an existing installation requires
the exact published v0.2.5 source. For apps pinned to demo images from a
previous bundle, v0.2.7 corrects the recovery export failure in v0.2.6.
See the [upgrade guide](docs/user/platform-upgrades.md#supported-transaction-boundary)
before upgrading a host with bundled demo apps.

M6 B/C public publication and internet attachment are deferred to a subsequent
iteration. The
[implementation plan](docs/m6-implementation-plan.md) and
[issue #40](https://github.com/piotrek1459/k8s-internal-platform/issues/40)
define an optional separate public gateway, guarded publication retaining home
LAN access, then one selected internet adapter and external acceptance. Increment A
passed [v0.2.1 publication and native Pi validation](tests/experiments/2026-12-14-v0.2.1-native.md),
including isolation and coordinated backup/reboot checks. Its optional gateway
is disabled by default. Public application creation and internet attachment remain
unavailable until those deferred increments. M5 remains implemented with its
physical restore/final acceptance deferred; the sequencing change does not mark
either milestone complete.

## Local startup

Prerequisites: a running Linux Docker engine (Docker Desktop on macOS), k3d,
kubectl, Node.js 22 with npm, Python 3, curl, tar and shasum. Go is required for
host-side development checks; the broker is compiled inside Docker for startup.
The pinned Helm CLI is downloaded automatically when necessary.

From the repository root:

```bash
./scripts/platform.sh up
```

This command creates or starts `platform-local`, builds the UI, broker and demo
images, publishes to a local registry, installs/upgrades the platform, checks
readiness, and starts a foreground UI port-forward. Its output identifies the
appropriate browser URL:

- First installation: **http://127.0.0.1:8080/setup**.
- Existing administrator: **http://127.0.0.1:8080/login**.

Keep the forwarding terminal open. For first-time setup, retrieve the bootstrap
token in another terminal:

```bash
./scripts/platform.sh token
```

The token belongs in the setup form. The administrator password selected in that
form is used for subsequent sign-in. Ctrl+C stops the forward; cluster data
remains available.

The default environment uses registry port **5002** and Kubernetes API port
**6446**, matching the manually established `platform-local` installation. An
existing cluster is reused only when its repository kubeconfig selects the
expected local endpoint. Existing installations without matching registry
configuration are rejected with instructions rather than recreated.

## Build and operate

One script provides the local workflow:

| Command | Effect |
| --- | --- |
| `./scripts/platform.sh build` | Build the embedded UI, broker and v1/v2/v3 demo images; no cluster or registry required. |
| `./scripts/platform.sh up` | Build, publish, install/upgrade and forward the UI. |
| `./scripts/platform.sh up --no-ui` | Perform startup without occupying a forwarding terminal. |
| `./scripts/platform.sh ui` | Reconnect the UI forward after a broker restart. |
| `./scripts/platform.sh image v1` | Print the published demo's exact image reference for the UI/API. |
| `./scripts/platform.sh demo v2` | Rebuild and publish demo v2 after source changes. |
| `./scripts/platform.sh forward APP_ID` | Access an internal application at `http://127.0.0.1:8081`. |
| `./scripts/platform.sh status` | Inspect cluster, broker and managed workload state. |
| `./scripts/platform.sh logs` | Follow broker logs. |
| `./scripts/platform.sh stop` | Stop the local cluster and registry while retaining their data. |

The default `up` command includes the build. A separate `build` invocation is
useful for preparing images without installing anything. Registry uploads remain
on the local machine. The v3 demo deliberately fails readiness and is intended
for controlled failure experiments.

## UI and API guides

- [UI walkthrough](docs/user/README.md): setup, deployment, application access,
  v1-to-v2 updates, scaling, revision history and troubleshooting.
- [API walkthrough and endpoint reference](docs/user/api-reference.md): cookie
  authentication, executable curl examples, asynchronous operations, updates,
  rollback and deletion.
- [Persistent applications](docs/user/persistent-applications.md): bundled
  SQLite/upload images, deployment and data-retention limits in published M5 A.
- [Retained volumes](docs/user/volumes.md): list/history, exclusive reuse and
  confirmed deletion in published v0.1.17; administrator B manual acceptance was reported on 2026-12-12.
- [Contributor guide](docs/contributor/README.md): build targets, checks, local
  configuration and script responsibilities.
- [Script inventory](scripts/README.md): local operations, thesis building and test/release entry points.

The [backup/restore guide](docs/user/backup-restore.md) describes the M5 C host
published maintenance command. Native backup/off-device copying and interruption
recovery passed in v0.1.19; [v0.2.1](tests/experiments/2026-12-14-v0.2.1-native.md)
also passed enabled-gateway backup/resume and reboot. Physical restoration and
final M5 manual acceptance remain deferred.

## Verification

`python3 -B tests/run.py unit` selects all fast suites. Required checks run on
every PR. Real-cluster E2E workflows run at 02:00 UTC nightly, manually and before
release publication; they build the platform and verify API/browser lifecycles,
failure locks and packaged images. The [test guide](tests/README.md) explains
prerequisites, reports and known acceptance gaps.

## Current scope

The implementation provides a local HTTP application workflow, immutable image
references, operation tracking, revision history, restart and verified restoration.
Private registry passwords are stored in Kubernetes Secrets. The local development
profile uses Internal exposure. Home installation profiles provide direct LAN
browser access and default LAN application routes with automatically assigned names;
SSH-only access remains an explicit option.
[Implementation status](docs/status.md) records reference-host results and the
remaining recovery boundaries. Application data volumes are published in
v0.1.16. Retained-volume management passed published v0.1.17 native validation.
Public HTTPS, physical restore and native cross-version upgrade acceptance
remain separate work.
The [audited implementation plan](docs/milestones.md) marks verified work and
separates remaining acceptance. The original M0–M4 core baseline is complete.
[Issue #16](https://github.com/piotrek1459/k8s-internal-platform/issues/16) records
completed LAN onboarding and UX acceptance. M5–M8 remain separate extensions;
the distribution portion of M7 is already partially implemented.

## Repository

| Directory | Purpose |
| --- | --- |
| `broker/` | Go API, authentication, durable worker, store, Helm and cluster adapters. |
| `web/` | Svelte administrator UI, embedded into the broker during build. |
| `api/` | OpenAPI contract. |
| `deploy/helm/` | Platform and managed application charts. |
| `docs/` | Design, user and contributor documentation. |
| `tests/` | Common runner, regressions, real-cluster/browser workflows and recorded experiments. |
| `installer/`, `release/` | Native host installer, OCI bundles and release metadata. |
| `examples/` | Healthy and deliberately unhealthy demonstration applications. |
| `scripts/` | Local build/startup, shared paths and thesis build. |
| `book/` | Engineering thesis LaTeX source. |
| `infra/`, `observability/` | Planned infrastructure, [private metrics and monitoring sequence](observability/README.md). |
