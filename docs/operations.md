# Installation, operation execution, recovery, and observability

Part of the [application platform plan](app-plan.md). This document covers the
host/installer lifecycle, how operations execute and recover, and the
observability profiles. System architecture is described in [architecture.md](architecture.md);
the application contract and data model are in [api-and-data.md](api-and-data.md);
networking and secrets are in [networking-and-security.md](networking-and-security.md).

## Current implementation boundary

`scripts/platform.sh` is the implemented local build/install/access workflow.
It creates or reuses a k3d cluster and local registry, builds native images and
installs the platform chart. The broker uses SQLite, a serial worker and a status
observer. [Local procedures](local-development.md) and the [status report](status.md)
record current commands, evidence and known gaps.

A dedicated Linux installer, native OCI packaging and manually dispatched release
workflow are implemented. Their procedures are documented in the
[installation guide](installation.md) and [release guide](../release/README.md).
Native Pi installation, LAN browser/API routing and same-version/reboot retention
have published v0.1.10 evidence, including native failure/retry/disclosure checks.
Published v0.1.11 also passed [native default/system/retention checks](../tests/experiments/2026-11-27-v0.1.11-native.md),
but application-rollout continuity failed (373/375). The [source routing correction](../tests/experiments/2026-11-27-rollout-routing.md)
passed [published v0.1.12 Pi acceptance](../tests/experiments/2026-11-27-v0.1.12-native.md).
The additional LAN/manual acceptance completed through v0.1.15 and the
[administrator record](../tests/experiments/2026-12-08-home-onboarding-acceptance.md).
Backup/restore, upgrades and metrics retain separate acceptance requirements.
Published v0.1.19 provides the root `platform-maintenance` command
for coordinated backup, verification, same-version restore and interruption
recovery. The [operator guide](user/backup-restore.md) defines the supported layout,
maintenance outage, recipient encryption and startup journal. The [M5 plan](m5-implementation-plan.md)
records accepted native backup/off-device-copy and interruption/reboot/resume
evidence; physical restore and final acceptance are deferred. Broker permissions and the cross-version
installation refusal are unchanged.
Local startup or a healthy update does not establish backup/restore acceptance.

## Reference hardware and operating limits

The platform runs on an administrator's own Linux host. Two targets are in scope:

- **Raspberry Pi 5** — the initial reference host: 8 GB RAM, 32 GB microSD,
  64-bit Raspberry Pi OS, ARM64. Initial development requires neither a domain
  nor additional hardware purchases.
- **Rented internet server (VPS/dedicated)** — a planned later target, typically
  AMD64, usually with more capacity and a public IP. The [deployment design](architecture.md#deployment-targets-host-agnostic-by-design)
  targets this environment. Native installation is [deferred to final validation](../tests/manual/final-validation.md).

The [reference evaluation](../tests/experiments/2026-11-26-core-evaluation.md)
retains actual host CPU/memory/swap/disk and small HTTP workload observations.
Source requests are 25m/48Mi and limits 250m/128Mi for this measured profile;
these values do not size arbitrary workloads or establish a generic minimum host.
Disk admission and storage-endurance evaluation remain separate requirements.
[K3s requirements](https://docs.k3s.io/installation/requirements)

Published v0.1.17 derives a soft Go memory budget from the broker container's
declared limit through the Kubernetes downward API. The default 256 MiB container
limit yields a 128 MiB Go budget, leaving room for mapped pages and transient
allocations. An explicit `GOMEMLIMIT` takes precedence. The hard Kubernetes limit
still applies to total container usage; this runtime budget does not guarantee
that arbitrary live workloads fit. See
[Go memory-limit semantics](https://pkg.go.dev/runtime/debug#SetMemoryLimit) and
[container resource fields](https://kubernetes.io/docs/tasks/inject-data-application/environment-variable-expose-pod-information/#use-container-fields-as-values-for-environment-variables).
Native acceptance and extension resource measurements remain separate gates.

The Pi's nominal 32 GB storage capacity is shared by the operating system,
platform, and applications. The installer checks free space for monitoring and limits snapshot size.
Application-wide disk admission and capacity reporting remain incomplete.
The wider operating requirements are listed below.

- Free disk capacity is measured after installation of the OS, K3s, and initial images.
- The full monitoring profile is optional, with bounded retention for images,
  application revisions, logs, and metrics.
- Reserved working space accommodates a new image while the previous image remains available.
- Disk pressure is displayed, and best-effort admission estimates reject new
  storage-heavy changes that would consume the configured reserve. Image expansion
  and later data growth still require monitoring; admission is not a disk quota.
- Image-cache management remains the responsibility of the container runtime;
  direct deletion of its files is prohibited.
- Admission thresholds are derived from reference-host measurements and recorded
  as versioned configuration. They do not constitute performance guarantees.
- Physical-host testing includes power supply, cooling, and storage health.

The lightweight profile is the default. Idle CPU/RAM usage, remaining disk
capacity, and the cost of one representative application are measured before the
full monitoring stack is enabled. Higher-capacity rented servers are evaluated
using the same measurement procedure.

## Installer workflow

The implementation provides `installer/install.sh` and GitHub-hosted native
OCI bundles for ARM64/AMD64. The [installation guide](installation.md) describes
its exact supported behavior: dedicated Linux/systemd host, read-only checks,
pinned K3s/Helm, image import, chart installation and SSH/loopback access.
Same-version reruns retain metadata. Ordinary installation refuses a different
version or an unrelated cluster. The [upgrade transaction](user/platform-upgrades.md)
passed on the reference Pi through [v0.2.11](../tests/experiments/2026-12-18-v0.2.11-native.md). `platform.sh` remains the Docker/k3d
development launcher.

The installer checks architecture, systemd, memory cgroups, RAM, free space and
installation ownership. Time synchronization, comprehensive network/CIDR and
firewall validation and stage-by-stage host recovery remain target requirements.
Normal private HTTPS management is implemented and has native v0.1.8/v0.1.9
evidence. The following sequence distinguishes broader installer requirements.

The production installer shall support execution from a source checkout before
release packaging. Its target sequence is:

1. A read-only preflight checks OS and architecture, cgroups, disk/RAM, time sync,
   outbound registry access, occupied ports, and network CIDR conflicts.
2. Existing installations and clusters are detected. Overwriting an unrelated
   cluster is prohibited. Existing-cluster installation may be introduced as a
   separately tested future mode.
3. The installation summary identifies selected components and the persistent data
   location. Disk reformatting and implicit changes to unrelated firewall rules
   are prohibited.
4. A pinned K3s release is installed with recorded configuration and secrets encryption.
5. Namespaces, service accounts, RBAC, network rules, and the platform PVC are
   created. Public listeners remain disabled or blocked until public mode is
   explicitly configured, including on hosts with publicly routed IPv6 and
   internet-facing rented servers.
6. The platform Helm chart is installed and its readiness check is verified.
7. Initial management access is provided through an authenticated SSH tunnel or
   port forward. A single-use, expiring bootstrap token is displayed locally.
8. The setup wizard creates the administrator account and configures private
   management access, LAN routing, optional registry credentials, and retention.
9. Built-in diagnostics verify the installation, with an optional demonstration deployment.
10. Installation version and progress are persisted so subsequent installer runs
    can resume safely or report the failed stage.

Linux ARM64 on the Pi is the first reference target for validation; Linux AMD64
is the second target. Published releases have native reference-Pi evidence in the
[installation reports](status.md#verification-available). Native AMD64 acceptance
is deferred under AC06. Docker Engine is not required on
the installed host because K3s provides the container runtime. Images are built
with Docker/Buildx on a development machine or in CI.

The manual in-cluster platform installation is required in M2 before installer
automation in M7. Its chart includes the broker Deployment, Service, persistent
SQLite volume, service account, and restricted RBAC. Acceptance requires successful
in-cluster Kubernetes API access and retention of platform state after broker pod
replacement. Application-volume support in M5 is independent of this requirement.

## Upgrade and uninstall

The current local launcher can rebuild and upgrade the platform while retaining
its volume. Published v0.1.19 verifies same-version backup and interruption
recovery; physical restoration remains deferred to final project validation.
The ordinary installer refuses cross-version replacement. The separate
[host upgrade transaction](user/platform-upgrades.md#supported-transaction-boundary)
checks the source and target, drains operations, stops writers and creates
a protected recovery point. Applying the target requires a verified off-device
copy. Before commit, recovery restores the source database, application data,
cluster state and host tools. After commit, resume completes the target decision.
A Helm rollback alone cannot reverse a database migration.

Only the reviewed machine-token migration may change the schema. Downgrades,
K3s or Helm changes, profile migration and automatic UI upgrades are outside
this transaction. Removing an application, deleting its volume and removing
the host installation are separate operations.

## CI/CD and release artifacts

GitHub Actions runs fast checks on every pull request and push to `main`:
uncached broker/demo Go regressions, UI type-check/lint/build, full OpenAPI
validation, shell/Python regressions and the chart matrix. `tests/run.py` is the
shared local/CI selector. The [test guide](../tests/README.md) documents exact
commands and boundaries.

The isolated E2E workflow builds the platform and verifies API/browser lifecycles,
actual workload/HTTP state, verified failed-rollout restoration, persistence through broker Pod
replacement, and installation of packaged OCI/chart artifacts on a second node.
It is scheduled at 02:00 UTC nightly, supports manual execution and gates release
publication. Scheduled/manual execution requires the workflow on the default
branch. Status contracts, Pod replacement and authenticated image pulls are required assertions.
Acceptance requires a non-empty suite with zero failures and zero skips; the
summary records the checked-out source commit and rejects absent/inconsistent evidence.
Untrusted PR code never runs on a host serving deployed applications.

The manually dispatched Release workflow takes a source branch (default `main`)
and version, captures that branch's HEAD, runs fast checks and E2E, and builds both
native architectures. After all gates succeed, it creates a tag at the tested
SHA and publishes a complete release. Normal publication is the default; the
optional `prerelease` input selects preview labeling without Latest. PR, branch and tag pushes do not publish
releases. The [release guide](../release/README.md) describes the form and retry
rules. The release assets comprise:

- ARM64 and AMD64 bundles with the broker, all demo OCI images and platform chart.
- The installer, installation guide, checksum list and off-device `upgrade-verify.py`.
- A release manifest with the source commit, per-image digests, upgrade
  compatibility data and pinned K3s and Helm versions.

The initial distribution imports OCI archives directly into K3s; GHCR is not a
prerequisite. This keeps first installation independent of registry credentials
and package visibility. Registry publishing and signed provenance can be added
separately. Published releases are immutable; draft uploads can be retried before
publication. Native Pi/AMD64 host acceptance is separate from cross-build and
containerized K3s evidence. The [upgrade guide](user/platform-upgrades.md) records
both verified Pi transitions and the v0.2.7 fix for older bundled images.

The application's pipeline builds, tests and pushes an image. The administrator
can select the version in the UI. M7 B also provides a [private deployment API](user/machine-tokens.md).
A client reads the application version, submits a digest with an idempotency
key and polls the returned operation until `succeeded`, `failed` or
`needs_attention`. A registry push alone leaves the running app unchanged.
[GitHub image publishing](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images)

The management endpoint remains private: automation requires an approved private-network
path, such as a VPN-connected runner or a dedicated trusted deployment runner.
The broker stores a hash and checks token expiry, revocation and scope.
Deploy permission allows new code to access the selected application's data
and Secrets. The [private CI example](../examples/private-ci/README.md) separates
the hosted GHCR publisher from a trusted private deployment runner. Only the
deployment job receives the app token. The [v0.2.8 rehearsal](../tests/experiments/2026-12-17-v0.2.8-validation.md)
published to a temporary registry and deployed to the Pi over private HTTPS.
The dedicated GitHub runner with GHCR and the clean AMD64 installation are
[deferred to final validation](../tests/manual/final-validation.md).
[GitHub private runner networking](https://docs.github.com/en/enterprise-cloud%40latest/actions/concepts/runners/private-networking)

## Deployment execution, recovery, and reconciliation

### Implemented execution and recovery

Transactional acceptance, frozen image/secret references, serial execution,
bounded image inspection and Helm calls, best-effort observation, revision
history and durable mutation locks are implemented. Configuration-only changes
preserve the recorded image digest.

Failed updates attempt restoration of the last successful execution snapshot.
Release identity, chart/values hashes and matching healthy live resources are
verified before the mutation lock is released. Interrupted operations require
the same target verification; a deployed status alone is insufficient. A new
restart snapshot retains the image digest and uses the operation ID as its token.
Unresolved results remain `needs_attention`. An administrator may retry the
existing blocked operation through `POST /apps/{id}/recover`; this does not clear
a lock without execution and verification. See [status](status.md).

The state diagram and normal/failure/recovery procedures below are the required
execution contract. They must not be interpreted as a currently available manual
recovery procedure or evidence that all transitions are implemented.

### Durable operation acceptance

SQLite provides the durable queue. A single worker initially executes mutations
serially across the installation, with at most one active operation per application.
The HTTP API and status observer remain responsive independently. In-memory
channels may wake the worker but must not be the only record of accepted work.

The request, candidate revision, operation, and audit event are stored transactionally.
The accepted request is durable immediately; its execution revision becomes
immutable after image resolution/normalization and before any Helm mutation.
The execution digest is frozen at that point and reused for any retry. Scale, restart,
configuration-only changes, and reapply preserve the current recorded digest;
rollback uses the selected revision's digest. They must not re-resolve a mutable
tag and implicitly change the application code. Stage transitions are recorded
before external actions.

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Running
    Running --> Succeeded
    Running --> Failed: no mutation verified
    Running --> Recovering: execution interrupted or failed
    Running --> NeedsAttention: ambiguous state
    Recovering --> Running: safe continuation
    Recovering --> Succeeded: target already applied
    Recovering --> Failed: restoration or cleanup verified
    Recovering --> NeedsAttention: recovery failed or unverified
    NeedsAttention --> Recovering: documented recovery initiated
    NeedsAttention --> Failed: first create superseded by tracked deletion
```

No transaction spans SQLite, Helm, and Kubernetes. Execution therefore requires
safe re-execution and recovery based on observed state; exactly-once execution
is not guaranteed.

`NeedsAttention` is durable and nonterminal. The application's active operation
reference remains set, preventing conflicting lifecycle mutations with `409`.
This invariant applies both to failures during uninterrupted execution and to
recovery after a process restart. A timeout or failed recovery attempt cannot
release the operation block. Unrelated applications may proceed when the worker
can do so without affecting the unresolved operation.

A blocked first create with no successful predecessor supports explicit deletion.
Its current version and an idempotency key are required. One transaction records
the original attempt as failed (`removal_requested`), retains its frozen evidence,
and transfers the lock to the queued delete operation. The worker uninstalls the
release and records the application as deleted only after cleanup succeeds.
Cleanup failure retains the new operation's lock and recovery retry path. This
does not enable overlapping execution or removal through an unresolved update of
a previously successful application.

### Normal deployment

1. Identity, application version, configured capabilities, and input limits are validated.
2. The accepted request is persisted and its operation ID is returned.
3. A newly selected image is resolved; other operations reuse the recorded digest.
   Architecture and available credential references are validated.
4. The normalized specification, image digest, chart version, and revision identity are frozen.
5. Referenced Secrets are verified and, where applicable, requested PVCs are
   created or reused with deterministic names and ownership labels.
6. The platform-owned chart is rendered with validated values.
7. Helm performs installation or upgrade with a bounded timeout and a recorded failure policy.
8. Rollout generation, ready instances, service endpoints, and requested routes are observed.
9. The revision is marked successful only after its completion conditions pass.
10. The result and sanitized diagnostics are published to history and the UI.

Completion depends on the action. A stop operation succeeds after the desired
generation is observed and application pods have stopped; it does not require ready
endpoints or a successful HTTP probe. Deletion succeeds after owned routes and
workloads are absent, with retained data still recorded. Deployment/update requires
the selected profile's readiness and managed exposure conditions; an independent
external reachability result remains a separate status.

SQLite links each operation to its target revision. Helm records that revision
ID in the release description; the frozen revision records the embedded-chart
digest and canonical values hash. Recovery compares those identities with the
stored Helm release, then verifies owned live resources against its manifest.
Application/release labels establish resource ownership. An arbitrary deployed
Helm release does not establish completion of the interrupted operation.

### Failed update and rollback

For supported stateless updates, the previous successful configuration is
retained. A rollout deadline failure records the candidate revision as failed,
collects diagnostics, and moves the operation to **Recovering** before a
controlled restoration is attempted. The restored workload must be verified.

Current source prepares restoration from the frozen first-party chart and values.
It resets the owned Deployment template, replicas and strategy, repairs the owned
Service port list without replacing its UID/address, and restores the canonical
Ingress spec or removes that owned route when the target is Internal. UID and
resource-version preconditions reject concurrent changes; foreign resources and
immutable selector changes are refused. Verification checks readiness, managed
field equality, complete ownership and extra resources, including explicit route
absence for Internal targets. Terminating Deployments, Services and Ingresses
cannot satisfy target verification even with stale Ready status.
A successful partial patch does not unlock an app
when later preparation, Helm apply or verification fails.

After verified restoration, the operation becomes **Failed**, with recovery
outcome **Previous version restored**. Effective desired state points to the
restored specification, and the failed candidate remains in history. The terminal
operation state, effective desired revision, and release of the application's
active operation reference are committed together.

If restoration fails or its outcome cannot be verified, the operation enters
**NeedsAttention** and retains the active operation reference. The attempted
revision remains failed, but the operation remains nonterminal. Diagnostics must
identify the unresolved state and the documented recovery procedure. An
interruption or broker restart is not required for this transition.

If validation fails before any cluster mutation, the operation can become
**Failed** after verification that the working release was unchanged. Failure
after a partially applied initial installation requires verified cleanup of owned
disposable resources before the operation can become terminal. Unverified cleanup
also requires **NeedsAttention**.

Automatic retries are bounded and restricted to classified transient failures.
Invalid configurations are not automatically resubmitted, and `NeedsAttention`
operations are not retried automatically. Explicit recovery follows the procedure
defined below.

After the cause has been addressed, supported recovery retry of an already failed
candidate restores its successful predecessor directly under the existing
operation/version guard. The candidate and its frozen identity remain unchanged;
the failed candidate is not deployed again. Pending/unknown Helm state is refused
before restoration repair and remains blocked.

Kubernetes/registry/Helm error boundaries return classified generic messages rather
than raw upstream bodies. Helm SDK debug callbacks omit dynamic arguments. New
failed Helm storage writes also replace raw failure descriptions before persistence;
classifying the returned SDK error alone cannot protect that earlier write.
Successful descriptions and historical records are preserved; the new sanitizer
does not remove raw errors that an earlier version already stored. This is a scoped
disclosure control, not a claim that arbitrary workload-generated output is safe.

Kubernetes reports stalled Deployments but does not automatically roll them back.
A pinned Helm SDK/tooling major and tested failure behavior are required; Helm 3
and Helm 4 expose different upgrade options.
[Deployment failure behavior](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/#failed-deployment),
[Helm upgrade options](https://helm.sh/docs/helm/helm_upgrade/)

An explicit administrator rollback creates a new platform revision containing
the selected successful configuration and applies it as a tracked change.
Platform revision IDs remain distinct from Helm revision numbers. Validation
covers image/secret availability and recorded storage identity. Persistent
applications retain the same claim through rollback; volume replacement is
refused. Data and
external services are not rolled back. Current rollback uses the recorded image,
Secret references and execution identity with the same embedded chart artifact.
A different chart digest is refused; historical chart retrieval and rollback
across chart changes are not implemented. Cross-version platform upgrades use a separate
[transaction and recovery procedure](user/platform-upgrades.md).

### Broker restart and ambiguous operations

One broker replica uses a replacement policy that prevents concurrent workers
from accessing the same SQLite file. Startup examines every nonterminal operation:

- A persisted **NeedsAttention** operation retains its state and active operation
  reference. Startup does not automatically retry or dismiss it.
- An already applied target release is verified before completion of the existing operation.
- An operation with no applied changes may resume using the recorded specification and digest.
- A pending or unknown Helm release remains blocked for operator diagnosis;
  recovery retry does not delete its storage records or force an unlock.
- An interrupted initial installation permits cleanup/retry only for owned
  disposable workload resources; independent Secrets, PVCs, and audit records are retained.
- Unverified recovery enters **NeedsAttention**, with diagnostics and a documented
  recovery action. Conflicting mutations remain blocked.

The supported recovery procedure for **NeedsAttention** requires an explicit
administrator action, records the recovery attempt, and transitions the same
operation to **Recovering**. The procedure inspects the persisted specification,
Helm history, and owned resources before applying a supported restoration or
cleanup. Verification must establish either successful completion of the original
target, an unchanged release, a restored previous configuration, or completed
cleanup. The corresponding terminal state and effective desired state are then
persisted together with release of the active operation reference. An unsuccessful
attempt returns to **NeedsAttention** and retains the block. No separate
unconditional unlock action is provided.

Deletion of Helm storage records solely to remove a lock is prohibited.
[Helm release states](https://helm.sh/docs/helm/helm_status/)

An existing application must continue running when the broker or its UI is
unavailable. Kubernetes handles ordinary pod replacement. The observer reports
workload status, while explicit read-only drift inspection compares owned fields; the initial version offers explicit **Reapply** using
`POST /api/v1/apps/{id}/reapply` and the same update mechanism. Operator changes
made during troubleshooting are not overwritten automatically.

## Observability profiles

### Lightweight profile: initial implementation

Structured broker logs, operation history, audit rows and cached observations
exist. Source application log/event browsing and drift reports are implemented
with bounded reads and metadata ownership checks. Published v0.2.9 adds
[administrator-only metrics](../observability/README.md) and a
[read-only host sampler](../tests/evaluation/README.md#lightweight-host-baseline).
The UI still needs current resource and disk readings with a clear unavailable
state. Automatic retention limits for logs, images and history remain planned.
The [diagnostics API](user/api-reference.md#application-diagnostics) records
redaction limits and availability semantics. Explicit Reapply normalizes owned
Service ports under UID/resource-version guards; preparation failure retains the
operation block. Ownership guards also apply to Helm restore/uninstall, including
resources removed from the old manifest. No inspection writes to the cluster.

- Structured broker logs with request, application, and operation IDs.
- Durable operation history and audit events in SQLite.
- Current workload status, recent Kubernetes events, and bounded pod logs in the UI.
- API latency, operation duration and active work on `GET /metrics`.
- Opt-in CPU, memory and disk observations on the native host.

Recent pod logs do not provide a durable searchable log archive. The UI and
documentation state the limits of log availability after restarts or pod replacement.

### Full monitoring profile: optional extension

The [optional profile](../observability/private-profile.md) runs Prometheus,
Grafana, Loki and Grafana Alloy in one namespace with four single-replica
Deployments and two stores. A separate operator command provisions the
profile and records [maintenance ownership](../observability/README.md#monitoring-maintenance).
Manual installation of additional writers blocks maintenance.
The [v0.2.11 Pi record](../tests/experiments/2026-12-18-v0.2.11-native.md)
covers effective retention, restart and failure signals, and a
[paired comparison](../tests/evaluation/README.md#paired-monitoring-comparison)
of CPU, RAM, disk and private HTTPS performance.
Grafana Alloy is the selected collector. Promtail reached
end of life in March 2026. [Grafana's Promtail lifecycle notice](https://grafana.com/docs/loki/latest/send-data/promtail/)

The provisioned dashboard covers deployment outcomes and duration, API errors
and latency, workload restarts, ready replicas, host pressure and free disk.
Alerts cover repeated failed deployments, sustained pressure and missing scrapes.
Monitoring UIs remain private. High-cardinality metric labels, including request
IDs and unrestricted application log values, are excluded.

This profile extends the observability capabilities of the lightweight profile.
The required core evaluation uses measurements available without the full stack;
M8 adds monitoring overhead and extended experiments. A higher-capacity rented
server may support longer retention, subject to the same measurements.
Distributed tracing remains optional and is distinct from the required audit history.
