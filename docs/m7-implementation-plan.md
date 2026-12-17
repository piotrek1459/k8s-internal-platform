# M7 — Repeatable distribution and safe upgrades

Updated: 2026-12-17. [Issue #44](https://github.com/piotrek1459/k8s-internal-platform/issues/44)
tracks acceptance. M7 implementation is available through v0.2.8. [M8](../observability/README.md) is in progress.
The [final validation checklist](../tests/manual/final-validation.md) covers
the M5 replacement-media restore, the M7 native AMD64 installation and the
private GitHub Actions deployment. M6 B/C remain a separate later iteration.

## Existing capabilities and remaining work

Published releases include native ARM64/AMD64 OCI bundles, a standalone Linux
installer, checksums and installation instructions. Pi fresh installation,
same-version reruns, LAN onboarding and the recorded backup/reboot workflows have
native evidence through v0.2.1. The reference Pi now runs
[v0.2.7](../tests/experiments/2026-12-17-v0.2.7-native.md). AC01–05 and AC07 are accepted.
The [v0.2.8 validation](../tests/experiments/2026-12-17-v0.2.8-validation.md)
covers release artifacts, 43 hosted E2E cases and a private workstation
deployment to the existing Pi. The documentation review covers AC10. The
final evidence review (AC09) awaits AC06 and AC08.

| Increment | Deliverable | Acceptance boundary |
| --- | --- | --- |
| A1 — Compatibility foundation | Release state/execution fingerprints, retained source metadata and an offline, read-only installed-host assessment. | Accepted through v0.2.3: source regressions, full release E2E, both native bundles and read-only assessment against the reference v0.2.1 Pi. No executable upgrade. |
| A2 — Upgrade transaction | Explicit supported source/target pair, consistent protected snapshot, durable write fencing and journal, target installation, verification and state-restoring recovery. | AC02–05 passed on the Pi across v0.2.5 and v0.2.7, including new writes during interrupted resumption. |
| B — Machine credentials | Published in v0.2.6. Hashed app-scoped read/deploy tokens, browser management, private API, audit attribution and reviewed schema transition. | Source checks cover authorization, real-cluster deployment and migration recovery. The v0.2.5 → v0.2.7 migration and scoped deployment passed on the Pi (AC07). |
| C — Private automation and portability | [Application workflow](../examples/private-ci/README.md) with separate publishing and deployment jobs. | Live ARM64 publication, deployment, polling and revocation passed from the workstation. The private GitHub Actions runner with GHCR (AC08) and clean AMD64 installation (AC06) are deferred. |

## Verification by increment

The table links the source checks, full release tests, asset verification and
host results independently. Automated browser checks and operator observations
are identified in the reports. Unexecuted manual checks remain open in #44.

| Increment | Source and regressions | Published artifacts and full E2E | Host and operator evidence |
| --- | --- | --- | --- |
| A1 | [Assessment](../tests/experiments/2026-12-14-m7-a1-source.md) | [v0.2.3 · 39 cases](../tests/experiments/2026-12-15-v0.2.3-upgrade-assessment.md) | [Five Pi assessment and guard cases](../tests/experiments/2026-12-15-v0.2.3-upgrade-assessment.md) |
| A2 | [Transaction](../tests/experiments/2026-12-15-m7-a2-source.md) and [import correction](../tests/experiments/2026-12-16-m7-native-import-source.md) | [v0.2.5 · 41 cases](../tests/experiments/2026-12-16-v0.2.5-publication.md) | [Pre-commit restoration](https://github.com/piotrek1459/k8s-internal-platform/issues/44#issuecomment-7786954918) and [post-commit resumption](../tests/experiments/2026-12-17-v0.2.7-native.md) |
| B | [Machine credentials](../tests/experiments/2026-12-16-m7-b-source.md) | [v0.2.7 · 42 cases](../tests/experiments/2026-12-17-v0.2.7-native.md) | [Pi migration, browser issuance and deployment](../tests/experiments/2026-12-17-v0.2.7-native.md#machine-tokens) |
| C | [Publisher and client](../tests/experiments/2026-12-17-m7-c-source.md) | [v0.2.8 · 43 cases](../tests/experiments/2026-12-17-v0.2.8-validation.md) | [Workstation to Pi](../tests/experiments/2026-12-17-v0.2.8-validation.md#private-arm64-rehearsal) passed. [GitHub runner and clean AMD64](../tests/manual/final-validation.md) deferred. |

The [installation guide](installation.md), [release procedure](../release/README.md),
[upgrade and recovery matrix](user/platform-upgrades.md#supported-transaction-boundary)
and [machine-token guide](user/machine-tokens.md) describe the supported paths.
Final acceptance requires all ten criteria in #44.

## Earlier verification and corrections

The [A1 source report](../tests/experiments/2026-12-14-m7-a1-source.md) records
176 passing regressions, five passing PR checks and 39 passing E2E cases.
The [v0.2.3 publication/native report](../tests/experiments/2026-12-15-v0.2.3-upgrade-assessment.md)
accepts A1 for the recorded reference scope: all six assets, both native bundles,
39 release E2E cases with zero failures/errors/skips, five native assessment/guard
cases and preserved reference state. M7-AC01 is accepted. The A2
[source verification](../tests/experiments/2026-12-15-m7-a2-source.md) passes
212 Python regressions, five PR checks and 41 E2E cases with zero failures,
errors or skips, plus actual systemd process supervision.
Published [v0.2.4 validation](../tests/experiments/2026-12-16-v0.2.4-native.md)
passes assets/release E2E, but native preparation exposes a compatibility-platform
consumer mismatch before writers stop. Supported cancellation preserves the
source. The [v0.2.5 publication report](../tests/experiments/2026-12-16-v0.2.5-publication.md)
verifies the corrected assets and 41 release E2E cases. The [v0.2.5 rehearsal](https://github.com/piotrek1459/k8s-internal-platform/issues/44#issuecomment-7786954918)
passed preservation, protected backup and pre-commit restoration on ARM64.
The [correction report](../tests/experiments/2026-12-16-m7-native-import-source.md)
records passing production-consumer/Pod checks on ARM64 and AMD64, 212 Python
regressions, five PR checks and 41 E2E cases with zero failures/errors/skips.

The [v0.2.2 native record](../tests/experiments/2026-12-14-v0.2.2-upgrade-assessment.md)
retains the original rejection of the installer's intended `root:kip-network`
`0750` home state and the passing source correction. Published v0.2.3 accepts that
layout with a regular root-owned `0640` home configuration in the service group;
source regressions retain rejection of writable, public, foreign-group and
symlinked state. The Pi stayed on v0.2.1 during A1. No fresh native v0.2.3 installation,
cross-version upgrade or state restoration was performed during A1 acceptance.

## A1 contract and assessment

The target bundle's `release.json` includes `upgradeCompatibility`:

- `formatVersion`: the compatibility metadata format.
- `migrations`: ordered SQLite migration names and SHA-256 content hashes.
- `applicationExecution`: a conservative fingerprint of application chart files,
  Helm execution code, domain types and pinned Go dependencies.

The installed release metadata is retained privately beside `release.env` after
successful installation. Published v0.2.1 predates this retention. Its exact source
commit, architecture and component pins have an explicit reviewed baseline in
`release/upgrade-baselines.json`; version ranges are not inferred. Unknown older
sources are refused. The baseline was derived from the unchanged broker inputs
at published commit `63f0652a1841fad13f39c22a6491d6536362892d`.

`install.sh --check-upgrade` requires an already downloaded target bundle and
checksum list. It validates bundle identity, source provenance, component pins,
owned-host maintenance inventory, live broker image/readiness and the actual
SQLite migration ledger. It rejects unfinished maintenance and a residual write
fence. The result contains only release identities, counts and compatibility
diagnostics; configuration, Secrets, sessions and volume paths are omitted.

`compatible-inputs` is an observation, not an upgrade authorization. Every result
sets `upgradeAvailable: false`. The assessment creates no backup, stops no writer,
reserves no maintenance window and performs no install. Temporary verified bundle
extraction is removed on exit. Normal installation still refuses a different
installed version. Frozen chart identities are inventoried, but the fingerprint
is not the serialized Helm chart artifact digest: A2 must verify the live frozen
artifacts before allowing execution.

See the [operator guide](user/platform-upgrades.md) for invocation and exit codes.

## A2 transaction implementation and review gates

The initial upgrade changes only the platform release while retaining the
same architecture, K3s/Helm pins, SQLite migration set and application execution
contract. K3s upgrades, schema migration, frozen chart replacement, downgrade,
profile/network migration, unmanaged workloads and multi-node clusters require
separate support and evidence. Compatibility must be rechecked under an exclusive
maintenance lock immediately before mutation; an earlier A1 report is insufficient.

1. Validate owned host state, exact source/target identities, recovery
   images/chart/helpers, snapshot headroom and the recovery destination. Retain
   verified source bundles and exact-digest workload OCI archives through recovery;
   cached metadata alone does not establish that every compressed layer is present.
   Reject unsupported state before mutation.
2. Persist an interruption journal and boot guard. Fence new mutations, acknowledge
   completion of admitted handlers, drain durable operations, stop ingress/network
   agents and prove that every relevant writer has stopped.
3. Capture and verify platform SQLite, K3s datastore, application volumes, host
   identity/configuration and installed tools/chart/release metadata. Keep a
   protected local recovery copy through the transaction and independently verify
   the encrypted off-device copy. The private decryption identity stays off the Pi.
4. Import target images, preserve existing Helm values and install the target.
   Keep mutation fencing active while verifying readiness, exact target identity,
   TLS identity, applications and data. A release must not accept new writes before
   the durable commit point.
5. Commit durably, remove the fence and resume external/private traffic. After
   commit, recovery must not silently rewind newly accepted writes.
6. On pre-commit failure, stop writers and restore the original state snapshot,
   chart, images and host helpers. Verify source identity and actual data before
   resuming traffic. If recovery is interrupted, the boot guard keeps writers
   stopped until explicit resume succeeds.

A2 is split into internal payload-verification, host-effects and transaction
modules, exposed through the installer and one `platform-upgrade` command. The
[operator guide](user/platform-upgrades.md#supported-transaction-boundary) records
prepare → independent encrypted-copy verification → apply, source recovery,
post-commit resume and staging cleanup. The boot guard validates a live
coordinator/boot identity; workload images are archived rather than relying on
cache retention. Source acceptance does not close native AC02–05.

```mermaid
flowchart TD
  F[Fence and drain] --> I[Protect exact recovery images]
  I --> S[Stop writers and verify cold snapshot]
  S --> C[Verify copied encrypted archive off device]
  C --> A[Apply target behind write fence]
  A --> V[Verify target and preserved state]
  V --> D[Durable target decision]
  A -->|failure or process loss| R[Restore and verify source state]
  V -->|failure or process loss| R
  R --> SD[Durable source decision]
  D --> H[Restore replica intent while API stays fenced]
  SD --> H
  H --> U[Durable unfencing phase]
  U --> O[Open API writes and finish traffic startup]
  O --> E[Archive decision and complete]
  O -->|interruption| U
```

Image collection uses the checked source bundles or exact registry digests,
including native CPU variants and original index identities. Private credentials
pass through stdin; the consumer import is exercised before writers stop. The
read-only status command observes durable state while the writer lock is held.
Systemd supervises the coordinator and descendants, including detached process
groups. After the `unfencing` boundary, resume never replays old replica intent.
Completed journals are archived so restored legacy maintenance helpers remain
usable. The separate stable coordinator is retained for later operations.

The current M5 backup resumes writers after completing its archive. M5 restore
requires a fresh same-version target. Neither directly implements this transaction.
Its reusable inventory/archive/validation primitives require explicit upgrade
orchestration. The broker's ordinary maintenance fence makes readiness fail; A2
uses a separate upgrade marker that permits readiness checks while preserving the
write barrier. Relabeling `helm rollback` as recovery is insufficient.

Source fault injection covers snapshot/target failure, partial recovery, process
death, post-commit write preservation and metadata-finalization interruption.
The hosted Linux integration exercises actual systemd child cleanup and stale
startup permits. Published native gates additionally require real Kine encoding,
target failure/recovery and controlled Pi reboot at journal boundaries.
Assertions compare administrator/session identity, history,
Secrets/credentials, CA, routes, PVC identity, SQLite rows and uploaded file hashes.
This logical recovery must be exercised during M7; it does not depend on deferring
the distinct M5 physical boot-media switch.

### Published native acceptance checks

The following checks use the checksummed published installer and verifier, with
the original installation retained as the upgrade source. The [v0.2.5 record](https://github.com/piotrek1459/k8s-internal-platform/issues/44#issuecomment-7786954918)
and [v0.2.7 report](../tests/experiments/2026-12-17-v0.2.7-native.md) distinguish
the pre-commit restoration and reboot from post-commit resumption.

| Check | Required evidence |
| --- | --- |
| Source baseline | Administrator/session, application history and exact image/Secret references; SQLite rows/upload hashes; CA/configuration, routes and PVC/PV identities. |
| Prepared cancellation | A verified cold archive and an independently decrypted off-device copy; invalid receipts leave the target unapplied; cancellation resumes the unchanged source. |
| Failed target | A controlled target failure before commit restores actual platform/Kine/application state, source image/chart/helpers and normal trusted browser access. Merely refusing a bad bundle checksum is insufficient. |
| Process loss and reboot | Actual coordinator loss and controlled reboot at selected pre-decision boundaries preserve the fence/startup refusal; explicit resume restores the source or finishes the durable decision. |
| Successful target | The published target runs with the original administrator/session, history, credentials, data, CA, routes and volume identities. No installation reset or new administrator substitutes for preservation. |
| Post-decision interruption | Writes accepted after the decision survive resume. Old replica intent is not replayed after unfencing. |
| Maintenance compatibility | Completed decisions remain readable; subsequent supported backup/same-version checks work, including after legacy-source recovery. Local staging cleanup retains the separately verified encrypted copy. |

Destructive fault injection is limited to the owned validation installation and
requires a recoverable baseline. Commands, fault boundaries and actual outcomes
belong in the native report. Native failure/recovery and reboot results shall not
be inferred from the Linux sandbox, the hosted systemd test or k3d.

## B — Application-scoped machine tokens

The [operator guide](user/machine-tokens.md) describes browser issuance,
deployment and polling. The administrator chooses one existing app, a lifetime
of 1–2160 hours and either read or deploy scope. The one-time value contains
256 random bits. SQLite stores its SHA-256 hash and non-secret metadata. The
private API rejects cookie/bearer mixing. Home HTTP blocks issuance and use.

Read scope exposes version, active operation ID and a minimal operation summary.
Deploy adds an idempotent digest change in the repository bound at issuance.
The broker checks the token again in the queue transaction, derives the spec
from the latest successful frozen revision and records the token ID as actor.
Revocation prevents new admission and retries. The worker completes previously
accepted operations. Deploy permission is equivalent to permission to run code
with the app's data and Secrets. Application deletion revokes its credentials.

The only reviewed six-to-seven transition starts at the exact v0.2.5 commit,
protocol and compatibility fingerprint. It appends the pinned
`0007_machine_tokens.sql` without changing the execution contract. Held checks
require the exact new empty table, one valid ledger entry and preserved prior
business state. Pre-commit recovery restores the complete source database.
A separate disaster restore revokes imported tokens to avoid reactivating a
credential revoked after the backup.

The [source evidence](../tests/experiments/2026-12-16-m7-b-source.md) covers
positive and negative API paths, browser issuance, real K3s deployment, broker
restart, migration and restoration. The [v0.2.6 attempt](../tests/experiments/2026-12-17-v0.2.6-native.md)
stopped during recovery image export. The v0.2.7 installer retained
the older local images, produced a new verified off-device copy and applied
the seventh migration. A new replica count survived post-commit resumption.
Browser issuance, a scoped digest update, terminal polling, denial outside
the selected scope and revocation passed on the same host.

## C and M8 boundaries

The [application workflow](../examples/private-ci/README.md) is a manual template
for a trusted private repository. A hosted job tests and publishes the demo to
GHCR. A dedicated runner with private management access submits the digest to
one existing app and polls the operation. HTTP 202 establishes admission.
A successful deployment also requires a terminal success and verification of
the new commit at the application URL. The [source checks](../tests/experiments/2026-12-17-m7-c-source.md)
use the same publisher and client with a disposable registry and K3s cluster.
The published v0.2.8 tools also passed on a trusted workstation connected to
the Pi over private HTTPS. The workload pulled its images from a temporary
registry through an SSH forward. The GitHub-specific rehearsal using a protected
application repository, GHCR and a dedicated private runner was deferred on
2026-12-17. It remains required for AC08.

The [final validation checklist](../tests/manual/final-validation.md) also
tracks native AMD64 acceptance. AC06 requires installation, deployment and
reboot on a clean rented AMD64 Linux server. Neither the ARM64 Pi nor the
hosted K3s run exercises this installation path.

M8 follows M7 with the full bounded Prometheus/Grafana/Loki/Alloy profile,
dashboards and exercised alerts, measured Pi CPU/RAM/disk overhead and extension
evaluation. Maintenance must recognize its owned controllers, namespaces and
storage before enabling that profile. Installing an unmeasured stack would not
complete M8. Public-app evaluation remains deferred with M6 rather than being
reported as executed.
