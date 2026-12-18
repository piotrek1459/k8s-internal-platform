# Verification guide

Fast, integration and disposable E2E checks are selected through
`python3 -B tests/run.py` from the repository root. Native release acceptance is
an explicit opt-in command documented below. Test tooling and fixtures are grouped under `tests/`. Go tests
remain beside their packages so that unexported behavior can be tested without
changing production interfaces solely for test placement.

| Location | Responsibility | Execution |
| --- | --- | --- |
| `broker/internal/**/*_test.go` | Domain, SQLite, worker, HTTP/auth, registry, Kubernetes and Helm adapter regressions. | Every PR. |
| `examples/http-demo/*_test.go` | Demo configuration, HTTP and logging regressions. | Every PR. |
| `tests/regression/` | CLI, rollback evidence, transcript, OCI packaging and installer guards. | Every PR. |
| `tests/checks/` | Broker/UI/API/chart checks and OpenAPI helper. | Every PR. |
| `broker/integration/` | Gated store/worker/Helm test using a prepared real cluster. | Explicit local invocation. |
| `broker/integration/fixtures/barrier/` | External admission/SQLite crash fixture using the broker's pinned Go module; excluded from release images. | Built and used by disposable E2E. |
| `tests/integration/` | Owned baseline cluster and direct Helm lifecycle experiment. | Explicit local invocation. |
| `tests/e2e/` | Fresh platform build, API/browser workflows and release-bundle installation. | Nightly, manual and release gate. |
| `tests/e2e/fixtures/workload/` | Controlled readiness and actual workload-origin requests; standard-library Go test image. | Fixture unit checks on every PR; real use in E2E. |
| `tests/evaluation/` | Explicit reference-host lifecycle, pull/cache and cgroup/HTTP system experiments. | Opt-in Pi/workstation run; evidence regressions on every PR. |
| `tests/manual/` | Primary install/browser click walkthrough, separate native operator checklist and historical v0.1.12 reference. | Administrator-run functional acceptance. |
| `tests/experiments/` | Dated curated evidence and historical reports. | Documentation. |

The [M5 implementation plan](../docs/m5-implementation-plan.md) specifies
SQLite/upload persistence, retained-volume, crash/ownership and coordinated
backup/restore coverage using this layout. Increment A adds package/fixture
regressions and API/browser/runtime-crash workflows in `tests/e2e/persistence.py`;
published v0.1.16 native reboot and administrator manual acceptance passed.
Increment B passed [36-case release E2E and published Pi validation](experiments/2026-12-11-v0.1.17-native.md);
administrator B manual acceptance was reported on 2026-12-12. C source adds
`maintenance_workflows.py` and the Linux fixture in `fixtures/maintenance/`: the
HTTP fence uses real K3s; actual age encryption, SQLite/files and SIGKILL recovery
use a sandbox whose service control is modeled. The expanded fixture includes a real
Kine-style Unix socket, kubelet-style setgid directories, directory-mode restoration
and hash-consistent attempts to restore the reserved socket path. The complete [C source run](experiments/2026-12-12-m5-c-source.md)
passed all 38 cases without failures, errors or skips. Source tests
do not establish replacement-storage recovery. [Issue #31](https://github.com/piotrek1459/k8s-internal-platform/issues/31)
tracks the criteria and source/release/native/manual evidence separately.

M6 A passed [39 source E2E cases with zero failures/errors/skips](experiments/2026-12-13-m6-a-source.md). Published v0.2.1 also passed
[39-case release E2E and native Pi A validation](experiments/2026-12-14-v0.2.1-native.md),
including normal browser, actual routing/RBAC, enabled backup and reboot. It adds `tests/checks/public_gateway.py`, `tests/regression/test_public_gateway.py`
and `tests/e2e/public_gateway.py` to the existing runners. Chart checks exercise
the actual maintenance validator against rendered resources and unsafe mutations.
The real K3s case verifies independent public/private TLS, class/namespace/label/
ExternalName isolation, forged Host/SNI/headers, RBAC, retained session/PVC/private
traffic, updates, restart and route withdrawal. IPv6 uses a loopback port-forward;
no internet/physical IPv6 acceptance is implied. Public app creation remains
unsupported. The Linux encrypted recovery fixture additionally restores modeled
public configuration and leaf-key state from its encrypted server component;
real systemd/Kine encoding and replacement-media recovery remain separate gates.

M7 A1 adds `tests/regression/test_upgrade.py` to the existing PR runner:
source provenance, component/schema/execution drift, actual ledger/runtime
observations, maintenance refusal, read-only host-file invariance and embedded
standalone-helper coverage. Bundle E2E validates the packaged compatibility
contract. These checks do not execute an upgrade or establish state-restoring
rollback; that transaction has separate A2 acceptance in
[issue #44](https://github.com/piotrek1459/k8s-internal-platform/issues/44).

The v0.2.2 native assessment exposed a missing permissions case: the original
fixture modeled `0700`, while the real home profile creates root:kip-network
`0750` state and `0640` home configuration. The regression now runs the actual
home credential/permission producer for both home profiles and checks read-only
compatibility. Negative cases retain rejection of group writes, public access,
foreign groups, unsupported profiles and symlinks. The
[v0.2.2 validation record](experiments/2026-12-14-v0.2.2-upgrade-assessment.md)
retains the original failure and source-candidate result. The corrected
[v0.2.3 publication/native record](experiments/2026-12-15-v0.2.3-upgrade-assessment.md)
accepts A1: both native bundles, 39 strict release E2E cases and the published
checker against the v0.2.1 Pi pass. Configuration/CA, pod/process identities,
business data and the assessment-baseline browser session remain unchanged.
Fresh native v0.2.3 installation, native AMD64 installation and actual
upgrade/state-restoring recovery are not established by this read-only check.

The [M7 A2 source report](experiments/2026-12-15-m7-a2-source.md) records
212 Python regressions, five passing PR checks, 41 E2E cases with zero
failures/errors/skips and independently retained systemd supervision results.
The [v0.2.5 native rehearsal](https://github.com/piotrek1459/k8s-internal-platform/issues/44#issuecomment-7786954918) subsequently verified upgrade, pre-commit recovery and reboot.

M7 A2 adds `test_upgrade_transaction.py`: durable decisions, receipt refusal,
SQLite/file preservation, partial-recovery retry, process-loss boundaries and
startup permit checks. Two additional full-E2E cases exercise a Linux sandbox
with actual age/archive verification, cold SQLite/file restoration and SIGKILL,
and real K3s held Helm replacement/broker loss with continuing write refusal.
The sandbox models systemd/Kubernetes. A separate hosted-Linux integration runs
the actual supervised wrapper, kills its coordinator and checks that a detached
child is killed and its startup permit becomes invalid. It runs on every PR and
in full E2E/release CI using `sudo python3 tests/run.py integration --suite
upgrade-supervision`; only its unique transient unit and private temporary tree
are affected. Native Kine/platform/systemd/reboot acceptance remains a published
release gate. Bundle E2E validates protocol metadata, extracts/executes the native
diagnostic binary and uses the same OCI/source-bundle checks as the adapter.
Go regressions cover authenticated image export, nested/multiarch/native-variant
identity, blob hashes and partial/over-budget archive removal.

The [v0.2.4 native record](experiments/2026-12-16-v0.2.4-native.md) retains a
preparation failure on an omitted ARM32 compatibility manifest and successful
source cancellation. The extended held-upgrade case publishes a synthetic
native/compatibility index in the owned registry, verifies that the foreign
manifest is omitted, reproduces default-import failure, calls the production
strict-platform consumer and starts a `Never`-pull Pod. It retains the original
repository and root digest, matching recovery and kubelet image authorization.
The [correction report](experiments/2026-12-16-m7-native-import-source.md) records
the passing ARM64/AMD64 consumer checks and all 41 full E2E cases passing with
zero failures/errors/skips. The [v0.2.5 release verification](experiments/2026-12-16-v0.2.5-publication.md)
covers the corrected publication.

The [v0.2.6 native record](experiments/2026-12-17-v0.2.6-native.md) covers
publication, a blocked second upgrade and cancellation on the Pi. The held
K3s workflow now assigns an earlier local demo digest, exports it through
containerd, removes its alias and checks that recovery restores its exact name.
The regression suite covers absent content, tag rejection, reuse of local
layouts, archive safety and failure before writer shutdown.

The [v0.2.7 release and native record](experiments/2026-12-17-v0.2.7-native.md)
reports 42 passing release E2E cases and successful second upgrade on the Pi.
It records the off-device check, token migration, coordinator loss, a replica
change accepted before resume and machine-token acceptance on the upgraded host.

M7 B adds [scoped machine-token coverage](experiments/2026-12-16-m7-b-source.md).
The Go suites exercise real SQLite and HTTP, including expiry, revocation at
admission, request isolation and redaction. `test_machine_token_upgrade.py`
checks release identity, compatibility and held-state comparisons. The browser
case issues credentials, deploys a digest for one of two apps, polls to success,
checks both live responses and verifies denial after revocation and broker
replacement. The disaster-restore case checks imported token revocation.
The upgrade sandbox includes 13 scenarios with additive migration success and
forced recovery of the original database. Its service and Kubernetes effects
are modeled. The separate hosted systemd test and real K3s tests remain required.

M7 C adds [private CI regressions](regression/test_private_ci.py) for workflow
permissions, Buildx output, credential isolation, TLS, retries and polling.
[`test_56_private_ci_publisher`](e2e/private_ci.py) publishes the current commit
to the disposable registry, checks that v1 still serves, deploys the digest,
verifies the live version and checks revocation. It runs in the existing nightly,
manual and release suites without a private runner or external registry secrets.
The [source report](experiments/2026-12-17-m7-c-source.md) covers the two
focused cases. [v0.2.8 validation](experiments/2026-12-17-v0.2.8-validation.md)
records all 43 release cases and a private workstation deployment to the Pi.
The [final validation checklist](manual/final-validation.md) tracks the
dedicated GitHub runner with GHCR, clean AMD64 installation and M5 physical
recovery.

M8 A adds [private metrics checks](e2e/broker_metrics.py). Case 57 exercises
an administrator session, anonymous refusal, probe exclusion and real create
and delete operations. Cases 50, 55 and 70 cover process restart, live bearer
and mixed authentication refusal, and one failed update after successful
restoration. Cases 76 and 77 check both home management origins and the demo
origin. Case 95 checks active gauges and terminal counts during a real broker
crash and blocked removal. All 44 cases passed on [v0.2.9](experiments/2026-12-17-v0.2.9-native.md). The
[host protocol](evaluation/README.md#lightweight-host-baseline) runs separately.
[Source and calibration evidence](experiments/2026-12-17-m8-a-source.md)
records the exact subset exercised before release.

M8 B adds [case 68a](e2e/monitoring_lifecycle.py), bringing the strict suite
to 45 cases. It uses four digest-pinned HTTP fixtures and two real local-path
claims in a disposable K3s namespace. A foreign ConfigMap blocks shutdown.
Configuration drift blocks resumption. Removing the drift permits startup
with both marker files intact. Namespace deletion checks the original UID.
Cases 69 and 69a cover the encrypted snapshot, interrupted restore, upgrade
recovery and legacy helper set in Linux containers. Service control is
modeled there. [Regression tests](regression/test_monitoring.py) exercise
ownership, capacity, archive validation and refusal of occupied target paths.
The [M8 B source record](experiments/2026-12-17-m8-b-source.md) distinguishes
real K3s observations from the file sandbox. All 45 cases passed in the
[v0.2.10 release](experiments/2026-12-17-v0.2.10-native.md). The published
installer helpers were also checked independently in the Linux fixtures
and on ARM64 k3d.

M8 C adds [case 68b](e2e/monitoring_products.py), bringing the strict suite
to 46 cases. It pulls the four pinned multi-architecture images on an owned
K3s node. It checks private collection, a real deployment, Grafana login
in Chromium, panel rendering, metric and log results, retention settings,
log filtering, network isolation, a four-writer restart, partial setup
and guarded removal. The
[rule fixture](e2e/fixtures/monitoring/alerts.yml) replays firing and recovery
with the deployed promtool. The M8 D extension also tests the 10% memory
boundary, the five-minute hold and recovery without stressing the host. The [source evidence](experiments/2026-12-17-m8-c-source.md)
records the limits of these checks. [Published v0.2.11 validation](experiments/2026-12-18-v0.2.11-native.md)
covers all 46 release cases, the upgrade, native collection and the
[paired evaluation](evaluation/README.md#paired-monitoring-comparison).
The [operator walkthrough](manual/m8-monitoring.md) records human observations.
Full-day physical expiry remains unobserved.

The hosted E2E job has a 75-minute limit after two previous runs took more than
58 minutes. The nightly 02:00 UTC schedule, manual dispatch, release invocation
and zero-skip acceptance gate are unchanged.

## Fast regression checks on every pull request

Local registry bootstrap uses the shared digest-pinned `REGISTRY_IMAGE` from
`dev/versions.env`, fetched from Docker's public ECR repository. Regression tests
execute both launcher paths to check the selected image, loopback binding,
owned-container reuse, foreign-container refusal and failure propagation. Full
E2E verifies the actual fresh registry's configured image against that pin.
This avoids Docker Hub's anonymous quota for this bootstrap image; other
dependencies retain their existing sources. See the
[release retry rules](../release/README.md#validation-and-publication).

Prerequisites: Go matching the module files, Node.js 22/npm, Python 3.10+, Bash,
curl and tar. Docker and a cluster are not required. Helm is installed under
`.local/bin/` using `dev/versions.env`.

```bash
python3 -m venv .local/checks-venv
.local/checks-venv/bin/python -m pip install -r tests/requirements.txt
PATH="$PWD/.local/checks-venv/bin:$PATH" python3 -B tests/run.py unit
```

Individual suites use `--suite broker`, `demo`, `python`, `ui`, `api`, `chart` or
`syntax`; the option may be repeated. For example:

```bash
python3 -B tests/run.py unit --suite python --suite syntax
```

| Workflow | Required checks |
| --- | --- |
| `broker.yml` | Broker/demo formatting, vet and uncached Go regression tests. |
| `api-chart.yml` | Python regression tests, shell syntax, full OpenAPI validation, chart lint/render/negative cases and embedded chart synchronization. |
| `ui.yml` | Dependency installation, Svelte/TypeScript checks, ESLint and production build. |

These workflows trigger on every PR without path filters and on pushes to
`main`. Existing regression coverage includes transaction rollback, immutable
image reuse, stale versions/observations, Secret deletion guards, registry
timeouts and mutation-header enforcement. Python cases cover CLI validation,
registry-specific digest selection, evidence integrity and safe release inputs.
Release-controller regressions check source-branch HEAD selection, version input,
existing tag/release conflicts, normal/prerelease selection, draft retries,
checksum failures and the order of remote publication steps without creating a
release. Progress regressions verify visible heartbeats, private-command silence
and redacted partial output on timeout. UI lint/build is
distinguished from browser acceptance.

## End-to-end workflows

The E2E suite requires a running Linux Docker engine (Docker Desktop on macOS),
k3d matching `dev/versions.env`, kubectl, Node.js 22/npm and Python 3.10+. Host Go
is not required: platform compilation runs in Docker. Native OCI packaging uses
an owned Buildx builder and additional temporary disk space. Linux CI installs
Chromium system dependencies with `--with-deps`.

```bash
python3 -m venv .local/e2e-venv
.local/e2e-venv/bin/python -m pip install -r tests/e2e/requirements.txt
.local/e2e-venv/bin/python -m playwright install chromium
PATH="$PWD/.local/e2e-venv/bin:$PATH" python3 -B tests/run.py e2e \
  --artifacts .local/e2e/run
```

The suite builds the actual UI, broker and demos; installs an isolated K3s
platform; and drives the running UI/API. Each run selects a random cluster name,
loopback ports, administrator password and dedicated kubeconfig. Tests verify
actual Kubernetes resources, Pod identities and application HTTP responses.
Owned forwards, clusters, registry data and the temporary builder are cleaned
in `finally` blocks. Existing installations and the default kubeconfig are not
selected. A forced machine shutdown or SIGKILL can bypass cleanup; artifact logs
identify the owned `platform-e2e-*` resources for inspection.

Local UI checks and E2E startup both run `npm ci` in `web/`. Run them serially in
one checkout or use separate worktrees. GitHub jobs already use separate workspaces.

CI summarizes strict acceptance before uploading artifacts. Uploads have a
five-minute timeout so an upload stall cannot consume the remaining job budget
before the summary runs. Upload failure still fails the workflow; missing or
invalid test evidence is never accepted.

Coverage includes:

- Invalid/valid browser bootstrap, login, logout, CSRF and consumed-token rejection.
- Invalid and unsupported requests without unintended application creation.
- API deployment, idempotent replay/conflict, update, stale versions, scale 2/0/1,
  rollback, deletion and retained history.
- A real client loses the backend's durably accepted response. Registry tag
  movement after freezing, original-key replay, broker replacement and Reapply
  preserve identity/digest, actual HTTP version and Helm chart/values hashes.
- Running-operation browser reload/navigation uses an observed pending Helm/
  running-unready container barrier, then explicit readiness release; one
  submission and one revision are retained.
- Actual managed-Pod requests reach platform health but are refused protected
  management/Kubernetes reads and mutations. Public-CA TLS verification, positive
  reachability controls, token absence and unchanged resource counts are required.
- Browser image inspection, wizard deployment, update, operation refresh, history
  rollback and deletion. Secret creation/version management selects the exact
  Kubernetes version; in-use deletion is refused and unused versions are removed.
- Browser credential creation/selection, incorrect-password errors, private image
  inspection and real kubelet pull, plus protected/physical credential removal.
- Immutable configuration Secret versions, write-only responses, deletion guards
  and configuration rollback.
- Partial Secret cleanup retains recorded identities and a durable reservation
  across broker replacement. New versions/references are refused; a guarded
  fixture repair permits explicit browser retry without adopting foreign objects.
- Bounded owned logs/events with real fixture masking, cross-app/copied-label
  denial, escaped hostile browser text and field-path-only drift. Explicit Reapply
  repairs changed Service port-list merge keys without replacing its identity.
- Missing images, explicit reapply after Service deletion, session/history survival
  and continued application traffic through broker Pod replacement.
- Unhealthy rollout with verified restoration of the prior snapshot before
  mutation unlock, plus preserved previous application traffic.
- Home HTTP/HTTPS profiles on real Traefik/Avahi, ordinary libc local names,
  HTTP insecure-context mutation keys and a normally trusted isolated browser.
  Fresh installer-code browser setup/replay refusal, UI default-LAN
  deploy/update/rollback/scale/restart/delete, cookie/origin separation,
  independent policies, forged-header refusal, self-lockout, name conflict/recovery,
  unprivileged agent restart and same-CA leaf renewal preserve application Pods.
  No home-profile resolver override or certificate-ignore flag is used. Physical
  multicast, systemd and Mac trust UI retain their native gate.
- Native OCI/chart packaging and startup on a second fresh node without a registry.
- An observed pending first install interrupted with runtime SIGKILL on the owned
  k3d node: unchanged Helm evidence, durable lock/409 across broker replacement,
  independent queued browser work without resubmission, and tracked first-deployment
  removal with retained history.
- Four deterministic crash boundaries: frozen before Helm mutation, pending Helm
  storage, applied/unready workload and deployed Helm before terminal SQL. Exact
  image/Secret/chart/values identity is retained while the registry tag moves;
  recovery either verifies the exact target once or preserves blocking/evidence.
- Failed restoration and failed verification across actual broker restarts for
  Internal-to-LAN, LAN-to-Internal and LAN hostname changes. Conflict guards remain
  active until supported retry verifies the previous snapshot and route/absence;
  failed-candidate fields are cleared without rerunning that candidate.
- Controlled raw/encoded configuration and registry-secret disclosure checks after
  real Secret/Helm/Deployment admission errors. Ordinary/diagnostic responses,
  SQLite/WAL/SHM with a positive control, raw broker logs, Helm values/history and
  failed descriptions, and sanitized artifacts are checked.

The six required cases `test_32` through `test_37` live in
`tests/e2e/recovery_matrix.py`; the external fixture's
[guide](../broker/integration/fixtures/barrier/README.md) describes scope, ownership
and cleanup. They add no test endpoints or pause switches to the production broker.
The [dated source report](experiments/2026-11-24-core-recovery.md) records the full
27-case CI result, exact tested source/artifact identities and the separate
published-release/native gate.

Status serialization and application restart are required assertions; no known-gap
skips remain. The runner and CI summary require a non-empty suite with zero
failures and zero skips; expected-failure waivers also fail acceptance. Missing
or inconsistent JUnit evidence fails the summary. Its source commit identifies
what was actually tested, so a historical summary cannot establish current behavior. Authenticated registry inspection and real kubelet pulls use only
the suite's owned registry and test credentials. Pending/unknown recovery and
failed restoration retain durable locks in unit and real-cluster tests. Public HTTPS
and native AMD64 installation remain separate acceptance boundaries.

`.github/workflows/e2e.yml` runs at **02:00 UTC daily**, through
`workflow_dispatch`, and as a reusable release gate. Fast checks continue on
every PR. Scheduled/manual workflows become available after the workflow file
is merged into the default branch. GitHub scheduling may run later than the
requested time. Release publication waits for E2E success and both architectures.

Long non-private commands print their start, a heartbeat every 30 seconds and
their exit code. Raw command output remains captured in sanitized artifacts;
private commands remain silent. Initial UI/image builds and cluster installation
can therefore take several minutes without streaming compiler output. The
unhealthy-rollout case intentionally waits for Helm's failure timeout. A heartbeat
indicates that the command is still running; command and job timeout limits remain
enforced. On command timeout, partial non-private output is retained and redacted.

Results include JUnit XML, step summaries, sanitized logs and masked browser
screenshots. CI retains them for seven days. Cookies, kubeconfigs, Secret
resources, raw bootstrap output and browser network traces are not uploaded.
Reports distinguish accepted workflows from known gaps; green fast checks alone
do not establish whole-platform correctness.

## Prepared-cluster integration

```bash
PLATFORM_INTEGRATION=1 PLATFORM_DEMO_IMAGE=REGISTRY/IMAGE@sha256:DIGEST \
  KUBECONFIG=PATH python3 -B tests/run.py integration --suite broker
python3 -B tests/run.py integration --suite helm
```

These commands require explicit preparation described in the
[local development guide](../docs/local-development.md). The Helm baseline
compares direct chart behavior with platform behavior; it does not establish
broker crash recovery.

## Current native follow-up

The [v0.1.15 report](experiments/2026-12-07-v0.1.15-home-native.md) accepts both
first-attempt published profiles with no pre-created CNI snippet, normal Mac browser
workflows and same-version/K3s restart/reboot retention. Release E2E artifact
`16051364314` matched SHA-256
`3d9f449aa2a9ca5c090aeae7c2747728202bc4bc5d20c6b2919fd2578e5c24bc`:
strict 29/0/0, both home profiles, 116/116 legacy HTTPS responses. Five fast checks
passed on source `15f21a3453bddc01d3b11269e6711cc7f935e42a`. Later documentation-only
changes retain this explicit tested runtime identity.

The [v0.1.14 report](experiments/2026-12-07-v0.1.14-home-native.md) preserves the
failed first fresh installation, direct NetworkManager/CNI cause and conditional
operator fault-injection results. Those were not repeated or relabelled as v0.1.15
executions. The [manual walkthrough](manual/README.md) contains complete installation
commands, image references, UI actions and a reusable result table. The
[2026-12-08 administrator acceptance](experiments/2026-12-08-home-onboarding-acceptance.md)
completes the remaining manual checklist in issue #16. It records an overall
operator report; per-step device details and new traces were not supplied.

The [v0.1.16 M5 A native record](experiments/2026-12-08-v0.1.16-native.md)
records published-image SQLite/file retention across lifecycle changes, guarded
recovery, same-version reinstall and actual reboot, plus retained deletion and
stateless compatibility. Release E2E passed 33 cases without failures or skips.
The [M5 A browser walkthrough](manual/m5-persistence.md) was accepted in the
[2026-12-09 administrator report](experiments/2026-12-09-m5-a-manual-acceptance.md).
The scenario remains unchanged. Increment B adds two source workflows in
`tests/e2e/volume_lifecycle.py`: real SQLite/file reuse after a failed first
deployment and actual guarded reclamation across a finalizer hold/SIGKILL, plus
browser list/details/reuse/typed confirmation and verified completion. Store,
cluster, worker and HTTP regressions cover migration, concurrent reservations,
identity/consumer/policy refusal, durable retry and metadata disclosure. Published
v0.1.17 passed [native API/browser/reclamation and reboot checks](experiments/2026-12-11-v0.1.17-native.md).
Administrator [manual](manual/m5-volumes.md) acceptance remains pending; backup/restore remains C.

The [B source record](experiments/2026-12-11-m5-b-source.md) retains exact tested
source, the downloaded artifact checksum, all 36 passing cases and the earlier
failed run. An additional source case checks repeated real logins after the volume workflows
without an unexpected broker container replacement/restart. Failure artifacts
include status-only broker termination evidence and redacted previous-container
logs, so process failure can be distinguished from a broken management forward.

## Historical reports

The [2026-12-06 home-onboarding source record](experiments/2026-12-06-home-onboarding-source.md)
retains 29 passing cases, both fresh home profiles, the artifact digest and the
separate final-PR/native gates. It does not record a published home-profile Pi pass.
The [v0.1.13 native record](experiments/2026-12-06-v0.1.13-home-native.md)
separately records both real Mac browser workflows, HTTP reinstall/reboot
retention, the failed first HTTP installation and outstanding hardware gates.

| Report | Scope |
| --- | --- |
| [2026-10-14 local baseline](experiments/2026-10-14-local-m0-m1.md) | Manual Helm lifecycle, timing and cross-build packaging. |
| [2026-10-26 review verification](experiments/2026-10-26-pr6-review-fixes.md) | Rollback evidence and transcript handling. |
| [2026-10-26 backend snapshot](experiments/2026-10-26-m2-broker-install.md) | M2 implementation boundaries. |
| [2026-10-31 UI verification plan](experiments/2026-10-31-m3-admin-ui.md) | UI snapshot and manual checklist. |
| [2026-11-08 local workflow](experiments/2026-11-08-local-workflow.md) | Healthy lifecycle and stop/rebuild. |
| [2026-11-08 manual release tooling](experiments/2026-11-08-manual-release.md) | Branch HEAD resolution, publication guards, versioned package checks and native-host boundaries. |

These reports preserve dated observations. New thesis measurements require
retained evidence, predefined repetitions and reference-host conditions from the
[evaluation plan](../docs/milestones.md#tests-and-thesis-evaluation).

## Native release acceptance

This is an explicit, stateful test against a dedicated installed ARM64 release;
it is not part of scheduled disposable CI. Management and Kubernetes proxy URLs
must use loopback SSH forwards. On the Pi, start the documented management
port-forward and an additional temporary root-readable Kubernetes proxy:

```bash
pkubectl proxy --address=127.0.0.1 --port=18001
```

Forward that proxy over SSH as well. The proxy grants Kubernetes administrative
access: keep both listeners on loopback and stop the temporary proxy after testing.
Download the release's `release.json`, then run from the checkout with the pinned
E2E dependencies and Chromium installed:

```bash
python3 tests/e2e/native.py --url http://127.0.0.1:8080 \
  --kubernetes-url http://127.0.0.1:18001 --version v0.1.12 \
  --release-manifest .local/pi/release.json --state .local/pi/access.json \
  --artifacts .local/pi/acceptance --setup
```

`--setup` explicitly authorizes first administrator creation on this test
installation. An existing account without the matching private state file is
refused. The state file has mode `0600` and contains the generated administrator
password and owned retained application ID; never commit or publish it. Reports
contain check descriptions and release identity, not credentials. The command
retains one healthy owned application for same-version reinstall and reboot checks.
For unprivileged Nginx compatibility, add
`--public-image docker.io/nginxinc/nginx-unprivileged:stable-alpine`. This optional
browser check uses port `8080`, readiness `/`, validates the temporary volume and
container hardening, checks actual HTTP, and removes only its own test application.
It requires reachable public-registry inspection/pulling. Add
`--blocked-first-removal` to verify a failed initial deployment, retained lock/409,
browser removal and retained failed history; this adds a deliberate Helm timeout.
Add `--diagnostics` to verify actual log/event fixture masking, copied-label and
foreign ownership refusal, escaped browser text, field-only drift and explicit
Service repair with stable UID/address. Raw sensitive log/event bodies remain in
memory. Fixture identities are saved privately before waits and cleanup uses
recorded UID/resource-version guards. Cleanup failure fails acceptance and retains
identities for inspection; a subsequent diagnostics run refuses unresolved state.
Published v0.1.5 passes the diagnostics reads/repair but fails Secret cleanup.
The correction introduced in v0.1.6 passed physical cleanup/retry verification in
published v0.1.7; v0.1.6 itself was not installed natively.
After reboot, restart the forwards and run the same command with `--resume`
instead of `--setup`. Cleanup of an installation requires separate explicit
operator action; the test never uninstalls K3s or deletes unrelated applications.

The [v0.1.5/Secret lifecycle report](experiments/2026-11-23-v0.1.5-secret-lifecycle.md)
retains the preceding failed v0.1.5 cleanup and source correction. The
[v0.1.7 report](experiments/2026-11-23-v0.1.7-native.md) verifies native
physical cleanup/retry, lifecycle, same-version reinstall and reboot.
The [core resilience report](experiments/2026-11-23-core-resilience.md) records
local lost-response/moved-tag, running-browser and workload-origin acceptance.
The [v0.1.9 report](experiments/2026-11-24-v0.1.9-native.md) records the corrected
published installer, trusted separate-workstation LAN browser/API workflows and
same-version/reboot retention. The [v0.1.10 native report](experiments/2026-11-25-v0.1.10-native.md) completes
the published recovery/security gate: forced failure/retry across replacements,
unchanged failed/frozen evidence, controlled disclosure scans and reinstall/reboot
retention. The [controlled evaluation](experiments/2026-11-26-core-evaluation.md)
retains repeated resource/system data, explicit native preset checks and old/source
chart request traces. The [v0.1.11 report](experiments/2026-11-27-v0.1.11-native.md)
records published defaults, repeated lifecycle/load, trusted browser and retention
checks, and the failed application-rollout continuity target (373/375). The [v0.1.12 report](experiments/2026-11-27-v0.1.12-native.md) accepts the published
routing correction; the manual follow-up was subsequently accepted in the
2026-12-08 administrator record. Artifact integrity, raw
resource/lifecycle recomputation and preservation of the failed continuity outcome
run on every PR. Helper failures and unconfirmed request timeouts remain
separate observations rather than passing attempts or claimed fixes.
The [routing correction study](experiments/2026-11-27-rollout-routing.md) retains
Pod/EndpointSlice/process/proxy observations and controlled delayed-provider
comparisons. The source private HTTPS regression spans update/rollback, actual
old-Pod retirement and a later observation interval, with endpoint refresh
delayed to 15 seconds. Candidate/native and source CI evidence are followed by the separate
[published v0.1.12 acceptance](experiments/2026-11-27-v0.1.12-native.md).
The [v0.1.4/diagnostics report](experiments/2026-11-23-v0.1.4-and-diagnostics.md)
retains its earlier release and separate source diagnostic acceptance.
The [v0.1.3 report](experiments/2026-11-23-core-acceptance.md) records the native
lifecycle, unpatched public-image deployment, reinstall/reboot and direct Helm
baseline. The [earlier Pi report](experiments/2026-11-22-raspberry-pi.md) retains
its original version-specific observations.

### Native partial Secret cleanup across broker replacement

After lifecycle/setup acceptance, the same runner supports a separate two-phase
check against its dedicated test installation. Reuse the matching private state
and published manifest; do not combine these phases with `--setup`, `--resume`
or other lifecycle flags.

```bash
python3 tests/e2e/native.py --url http://127.0.0.1:8080 \
  --kubernetes-url http://127.0.0.1:18001 --version v0.1.7 \
  --release-manifest .local/pi/release.json --state .local/pi/access.json \
  --artifacts .local/pi/secret-hold --secret-cleanup-phase hold
```

Hold creates/versions a Secret through the browser, verifies exact contents
privately, checks API/browser refusal while referenced, then deletes its own app.
A UID/resource-version-guarded ownership change on v2 causes a controlled partial
cleanup: v1 is removed, v2 refused, metadata reserved and new dependencies rejected.
Resource identities and the original session cookie are saved privately.

On the Pi, replace the broker with the documented installer-owned tool:

```bash
pkubectl -n platform-system rollout restart deployment/platform
pkubectl -n platform-system rollout status deployment/platform --timeout=120s
```

Reconnect the management port-forward after replacement and confirm `/readyz`
reports `status: ready` and `cluster: available`. Keep the temporary loopback
Kubernetes proxy/SSH forward available. Then resume from the workstation:

```bash
python3 tests/e2e/native.py --url http://127.0.0.1:8080 \
  --kubernetes-url http://127.0.0.1:18001 --version v0.1.7 \
  --release-manifest .local/pi/release.json --state .local/pi/access.json \
  --artifacts .local/pi/secret-resume --secret-cleanup-phase resume
```

Resume requires a changed broker container identity with the same metadata PVC
and original saved session. It verifies the pending UI and refusal before repair,
restores only the recorded fixture's ownership under UID/resource-version tests,
and finishes through browser retry. All versions/metadata are removed and app
history remains; the dedicated cookie is revoked/removed. Interrupted/changed
identities require inspection rather than forced cleanup. The broker replacement
is an explicit operator step; the test never uninstalls K3s or resets other data.

The native deletion check allows up to 60 seconds for Pod garbage collection
after the tracked delete operation completes. Deployment deletion and dependent
Pod deletion are asynchronous. A remaining Pod after that deadline fails the check.

## Core milestone audit

The [M0–M4 checklists](../docs/milestones.md) distinguish completed implementation
from extension work. The core baseline is complete; the additional manual
LAN/UX checklist was accepted on 2026-12-08 in
[issue #16](https://github.com/piotrek1459/k8s-internal-platform/issues/16).
The old standalone nightly run on commit `076d1fc` predates PR #14 and its two
conditional skips. Historical reports retain their original results; current
status/restart tests are mandatory and the updated policy rejects any skipped
E2E workflow. Secret-reading test commands are private; known secret plaintext
and base64-encoded values are redacted from retained diagnostics.

### Private LAN HTTPS acceptance

`test_75_private_lan_https` exercises the source gateway in the owned disposable
cluster. It creates an ephemeral CA/leaf and existing TLS Secret, binds the
explicit node IPv4 address and verifies actual HTTPS using CA/hostname checks.
An untrusted CA and unknown SNI are refused. Browser login/deployment and URL
reload use a controlled leaf-SPKI pin without modifying system trust; management
cookies must be Secure/HttpOnly/SameSite=Strict and absent on the app hostname.
The actual app serves HTTP v1, then v2 and rolled-back v1 through its route with
bounded convergence. An independent CA/hostname-verified HTTP/1.1 observer records
actual requests across update and rollback; every sampled request must succeed,
and the sanitized trace is retained even on failure. App-origin CORS/CSRF attempts cannot revoke the management
session. Tracked Internal/LAN/hostname transitions verify actual HTTPS, effective
URLs and removed-route responses. Reserved/duplicate names, an Internal app, an
excluded source with forged forwarding headers and IPv6 are negative cases.
The original platform configuration is restored and only owned
fixtures are removed; the suite then deletes its disposable cluster.

`tests/regression/test_private_lan.py` validates native configuration and real
OpenSSL certificate/key preflight without root/cluster access. Chart checks
refuse wildcard/public/invalid listeners, permissive source networks and
overlapping management/app names. Go regressions cover hostname policy, atomic
rollback reservations and successful-revision URL selection.

Source acceptance does not complete [native LAN acceptance](../docs/private-lan.md).
After merge and manual release publication, that release must be installed on
the reference Pi and verified from a separate LAN device with real DNS/hosts,
CA trust, actual app HTTP, Secure cookies, private-listener isolation and reboot.
The sequence is one PR, release, validation, then the next implementation PR.

The [dated source acceptance report](experiments/2026-11-24-private-lan.md) records
the full 21-case CI result, exact source/artifact identities, scope of the earlier
focused run and outstanding published-release/native gates. Native mode also
refuses an older bundle without private listener support before Helm changes;
that read-only compatibility preflight has its own fast regression.

Certificate preflight is exercised on Ubuntu 24.04 in the Python/OpenAPI PR job,
matching `Release.verify`; both log `openssl version`. The
[compatibility follow-up](experiments/2026-11-24-private-lan.md#release-verification-compatibility-correction)
records why `x509 -checkhost` exit status was insufficient on OpenSSL 3.0 and the
81-case regression results on OpenSSL 3.0.13 and 3.6.2. Valid private-CA-issued
leaves remain accepted by installer identity checks without configuring OS trust.

## Reference-host system evaluation and manual acceptance

The [evaluation guide](evaluation/README.md) defines explicit native commands,
owned cleanup and retained raw evidence. The [fixed protocol](../docs/evaluation.md)
separates system measurements from the [manual E2E walkthrough](manual/README.md).
The latter provides every setup/lifecycle/cleanup command and a functional result
checklist. The former timed human comparison and CSV tools were removed; no human
operator-time or usability result is inferred. The fast Python suite
checks incomplete data, invalid statistics, cache classification and fixture
ownership without contacting or mutating a cluster.

## M5 C source recovery coverage

`test_68_maintenance_fence` exercises the real K3s broker barrier and draining
without restarting its Pod. `test_69_encrypted_recovery_workflow` uses a Linux
sandbox with actual age encryption/decryption, SQLite/files, corrupt/wrong-key/
occupied-target refusal, removed source, real SIGKILL during backup and partial
restore, guarded resume and session revocation. Service control and physical
off-device media are modeled in that sandbox; published native systemd/reboot
and replacement-storage acceptance remain separate mandatory gates.
Fast regressions cover the journal/lock, boot phases, private input ownership,
archive identity/hash/path/type guards and diagnostic disclosure.
