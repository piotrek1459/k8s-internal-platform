# M5 — Application persistence and verified recovery

Updated: 2026-12-13. Increment A is published in v0.1.16; source, publication,
native checks and administrator-reported manual acceptance are complete for A.
Increment B passed source verification: all 36 full E2E cases passed without
failures, errors or skips; the [source record](../tests/experiments/2026-12-11-m5-b-source.md)
retains the tested implementation and artifact identities. Published v0.1.17
passed [automated native validation](../tests/experiments/2026-12-11-v0.1.17-native.md).
[Administrator B acceptance](../tests/experiments/2026-12-12-m5-b-manual-acceptance.md) was reported on 2026-12-12. C is implemented and [source-verified](../tests/experiments/2026-12-12-m5-c-source.md):
38 E2E cases passed with zero failures, errors or skips; five PR checks and 151
Python regressions passed. Published v0.1.19 now adds native backup, interruption
recovery and verified off-device copying. Physical replacement-storage and final
manual gates remain open.
[Issue #31](https://github.com/piotrek1459/k8s-internal-platform/issues/31)
owns execution status; this document owns the design, acceptance contract and
implementation sequence.

Published v0.1.18 passed release E2E and first fresh home-HTTPS installation,
but [native backup preflight refused](../tests/experiments/2026-12-12-v0.1.18-native.md)
Kine's runtime socket and normal setgid volume directories. A focused source
correction passed [38-case complete source E2E](../tests/experiments/2026-12-12-native-backup-fix-source.md)
with zero failures, errors or skips and all 154 local Python regressions. The
fixed release v0.1.19 passed [native validation](../tests/experiments/2026-12-13-v0.1.19-native.md):
actual encrypted backup, independent off-device decryption/verification, native
SIGKILL/reboot startup gating and supported resume. AC09 has native evidence;
physical restore and AC10–12 remain pending. No physical acceptance is inferred
from source tests or payload verification.

On 2026-12-13, the administrator deferred the physical replacement-storage
rehearsal to final project validation. The result remains **deferred / not run**;
this scheduling decision permits subsequent work without completing AC10–12.
The final sequence is physical boot/restore with the source unavailable, recovery
and dataset verification, then administrator review and M5 acceptance. No
automated test is disabled or counted as passed by this deferral.

M0–M4 and the additional LAN onboarding acceptance remain complete. This extension
adds application data protection; the existing platform metadata PVC is not M5
application storage. M6 public routing and full M7 distribution remain separate.

## Goal and confirmed reference workload

An administrator shall deploy an HTTP application with one persistent volume,
operate it through the existing UI/API and recover its data from an off-device
backup. The selected reference workload is a single container with a SQLite
database and uploaded files, confirmed on 2026-12-08. It shall expose a small web
form for creating records and uploading/downloading files, plus deterministic
API checks. Database rows, database integrity and downloaded file hashes provide
data evidence independently of Kubernetes readiness.

The reference workload is a test/demo fixture, not the separate final application.
It shall be built from repository source for ARM64/AMD64 and included in release
packaging before native acceptance. No registry account or manually imported
external test image shall be required. SQLite compatibility shall be explicit;
code rollback shall never be presented as database migration reversal.

## Existing implementation and required changes

At merged baseline `fd4275bb484c8f92f46482bded889b9a3e51b662`:

| Area | Observed baseline | M5 change |
| --- | --- | --- |
| API | `storage` accepts only null; application storage is rejected. | Validated new-volume/reuse forms and volume lifecycle responses. |
| Domain/store | Revisions contain no storage specification. The initial schema has an unused `volumes` placeholder. | Forward migration, volume identity/reservations, storage snapshots and recovery checkpoints. |
| Application chart | Read-only container root and ephemeral `/tmp`; no application PVC. | Existing-claim mount and persistent `Recreate` strategy; preserve stateless behavior. |
| Worker/recovery | Durable app operations, frozen Helm identity and ownership checks. | Provision/verify storage, guard attachment and retain data through failures. |
| Broker permissions | App-namespace PVC access; read-only PV/StorageClass access. | Keep that boundary; no broker host mounts, cluster-admin or arbitrary PV mutation. |
| UI | Stateless lifecycle and retained operation history. | Storage selection/details, retained-volume list, reuse and separate destructive deletion. |
| Recovery tooling | No accepted coordinated backup/restore. Installer refuses cross-version changes. | One host maintenance entry point and verified same-version recovery. Upgrade refusal remains. |

The storage capability is orthogonal to the existing HTTP workload profile:
`profile: http` remains valid; non-null `storage` selects persistent behavior.
No new workload type or arbitrary Kubernetes manifest input is required.

## Storage contract

One application may reference one platform-managed PVC in `platform-apps`, at one
clean absolute container path, using the tested K3s `local-path` class. Initial
examples are `{"size":"1Gi","mountPath":"/data"}` for new storage and
`{"existingVolumeId":"vol_01","mountPath":"/data"}` for explicit reuse.
The new-volume form is published in v0.1.16; explicit reuse is published in
v0.1.17. Published v0.1.16 still refuses the reuse form.

- New and existing-volume forms are mutually exclusive. Quantities must be
  positive and valid; unknown fields, host paths and system mount targets such
  as `/`, `/proc`, `/sys`, `/dev`, `/tmp` and service-account paths are rejected.
  The exact allowed-path policy is tested before implementation acceptance.
- The server selects the supported class. Clients cannot supply a PVC/PV name,
  raw host path or arbitrary class. The broker derives claim names from volume
  identity and records namespace, PVC UID, bound PV identity and node mapping.
- Requested size is a provisioning request, not an enforced filesystem quota.
  The local-path provisioner does not enforce the capacity limit. The UI shall
  state this accurately; backup preflight measures destination space and native
  acceptance records source free space. Automated disk monitoring remains M8.
  See [local-path capacity limitations](https://github.com/rancher/local-path-provisioner#cons).
- The persistent policy accepts replicas zero or one and uses `Recreate`.
  Update downtime is expected. Controlled restart/update/recovery shall wait for
  old consumers to terminate before permitting another writer. `ReadWriteOnce`
  permits multiple Pods on one node and is not single-writer enforcement.
  [Kubernetes access modes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/#access-modes)
  and [Recreate behavior](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/#recreate-deployment)
  define those limits; manual cluster mutation remains outside normal platform control.
- PVC ownership is independent of the application Helm release. No Deployment
  owner reference or chart-owned PVC may cause data removal on uninstall.
  Persistent files use the non-root workload identity; no recursive privileged
  permission repair or arbitrary file access is added to the broker.
- In-place conversion between stateless/persistent modes, volume replacement,
  mount changes, resizing and class migration are rejected in this increment.
  Update, restart, reapply and rollback retain the same storage identity.
- A stopped app still owns its volume. Failed initial deployment retains the
  volume for inspection/retry or explicit later deletion; failure is not proof
  that application data is disposable.

Local storage provides retention across workload replacement, not host redundancy.
Application files, platform SQLite and the K3s datastore are separate data sets.
The C host maintenance command coordinates all three; published native recovery
acceptance remains separate.

## Identity, attachment and failure handling

Creation shall reserve the volume/application association in the same durable
acceptance transaction as the app and queued operation. Duplicate requests reuse
the reservation. A concurrent attachment or deletion cannot win the same volume.
The reservation includes a creation nonce carried by the intended PVC. A lost
create response permits discovery only of that matching owned intent; once a UID
is recorded, a replacement UID is refused even when the name/labels match.
Forward migrations preserve existing accounts, sessions, revisions and null-storage
requests; old migrations are not edited.

The worker shall ensure the deterministic owned PVC, record its UID and freeze
resolved storage identity with the chart/values snapshot before Helm apply.
Provisioning with `WaitForFirstConsumer` must permit the workload to be scheduled
before requiring a bound claim; waiting for binding before creating a consumer
would prevent progress. Completion then verifies the bound claim, expected mount,
managed fields and actual data. See the
[provisioner configuration](https://github.com/rancher/local-path-provisioner#configuration).

Retries shall not create a second claim or adopt a foreign/replaced claim with
the same name. Missing/replaced identity, terminating consumers or ambiguous
ownership retain a durable blocked state and actionable metadata diagnostics.
Crashes around reservation, PVC creation, Helm apply and terminal recording shall
be exercised. Frozen image/chart/Secret behavior remains intact.

Deletion of an application removes workload/routes and retains its PVC and volume
history. Its attachment remains reserved until old Pods/consumers are absent.
A retained volume is reusable only after verified detachment; a stopped app is
not detached. Former associations remain in history. Existing and concurrent
references, storage class, mount compatibility and recorded PVC/PV identity are
validated before reuse. An old application cannot roll back into a volume now
owned by another app.

Volume erasure is a separate, explicitly confirmed action using the volume's
version and recorded Kubernetes UID/resource-version guards. Durable deletion
reservation blocks new attachments and survives broker replacement. Completion
requires verified claim removal and the supported provisioner's reclamation
outcome; finalizers or uncertain state remain pending/blocked, not successful.
The broker does not delete host directories or mutate arbitrary PVs. Runtime
verification uses owned PVC/PV identity and API removal under the supported
reclaim policy; native acceptance additionally verifies removal of the owned
test backing directory on the pinned provisioner. This is logical reclamation,
not a forensic secure-erasure guarantee. Foreign objects are refused.
Metadata/history retain a deletion
tombstone without retaining data contents.

## UI and API surface

The target API additions are authenticated management operations under `/api/v1`:

| Surface | Required behavior |
| --- | --- |
| App create | Optional new storage or explicit retained-volume reuse; normal idempotent app operation result. |
| App read/history | Requested/resolved volume identity, mount, association and observed state; no raw host paths or file contents. |
| App mutations | Same volume across supported lifecycle actions; persistent scale limit and immutable storage contract. |
| `GET /volumes` and `GET /volumes/{id}` | Owned volume metadata, requested size, observation time, current/former app association and retained/deleting/blocked state. |
| `DELETE /volumes/{id}` | Explicit confirmation, optimistic version and mutation protection; durable deletion result and safe retry. |

Increment B specifies deletion in OpenAPI: `DELETE /volumes/{id}` requires
`{"version":3,"confirmation":"vol_..."}` and returns 202 with a volume status
Location. GET reports `deleting`, `deletion_blocked` or the retained `deleted`
tombstone. The background reconciler resumes durable `volume_deletions` work
after broker replacement. A blocked deletion retains its reservation and requires
an explicit retry; the originally accepted version can replay a lost response.
No fabricated application or privileged file deletion is involved. Association
history survives repeated reuse. See the [volume guide](user/volumes.md).

The app wizard shall offer **Temporary storage** or **Persistent storage**, size
and mount fields, and a visible single-instance/downtime explanation. App details
shall display the volume and supported actions. The volume screen shall show
retained data, offer explicit reuse and require a named confirmation for erasure.
Normal deployment/reuse/deletion is browser-driven without SSH or kubectl.
Maintenance backup/restore is an administrator host operation because it must
stop the broker and handle host/K3s state; it adds no privileged browser endpoint.

## Coordinated backup and restore

The first supported mode is an explicit maintenance window on the single-node
installation. One checksum-covered, installed host maintenance entry point shall
provide backup, verification and restore subcommands. The CLI name, encryption
format and arguments are finalized in increment C and documented with executable
commands then; no unimplemented command is presented as usable here.

### Backup set and consistency boundary

The manifest shall identify the platform release/source, K3s/datastore type,
schema/chart identities, installation/node identity, volume/PVC/PV mapping,
original running/stopped states, timestamps, encryption format and component
checksums. Secret values, server tokens and private keys shall never enter logs,
public test artifacts or the manifest's public metadata.

The encrypted set contains:

1. A consistent platform SQLite copy and required platform/installer settings.
2. The actual K3s datastore, server token and required configuration/key material,
   including protected Secret state. SQLite and embedded-etcd backup paths are
   different; unsupported datastore modes are refused rather than guessed.
3. Each selected application volume, including reference SQLite and uploads,
   plus host network/discovery settings and protected CA/signing material needed
   to recover the existing HTTPS identity.

The reference mode is the installer's single-node SQLite K3s datastore, subject
to runtime detection. The required server token is documented in
[K3s backup and restore](https://docs.k3s.io/datastore/backup-restore).
Protected recovery export of host PKI is a deliberate exception to runtime
on-host custody: root performs recipient-encrypted export, and the decryption key
stays outside the Pi. Runtime CA access and broker permissions remain unchanged.
The archive contains credentials and is never attached to the GitHub issue.

Maintenance shall block new mutations, drain accepted work and refuse unresolved
operations. It records intended states, gracefully stops application writers,
then stops platform/host-agent writers and K3s as required for the selected copy
method. All relevant writers must actually be absent before copying. Stopping
the K3s service alone leaves its containers running; this is explicitly verified
rather than assumed. [K3s stopping behavior](https://docs.k3s.io/upgrades/killall)

SQLite shall use its supported backup API or a verified fully stopped copy with
WAL consistency. Reference application writes remain stopped across both the
database and upload copy, preserving their common consistency boundary.
[SQLite backup API](https://www.sqlite.org/backup.html)
Partial or interrupted backups never acquire a verified-complete manifest.
Temporary plaintext is restricted and cleaned; sufficient staging/destination
space is checked without filling the Pi disk. Safe resume/recovery from an
interrupted maintenance command is recorded and tested.

Encryption occurs before off-device transfer. At least one checksum-verified
copy must leave the Pi's primary storage; a directory on the same microSD is
insufficient. The proposed first destination is administrator-controlled Mac
storage over authenticated SSH. Actual destination, recipient and key recovery
availability are inputs before native backup validation, not assumed credentials.
No backup schedule or public object-store dependency is required initially.

### Restore rehearsal and success criteria

Restore is restricted to the same platform/K3s versions and a tested replacement
storage layout. Cross-version upgrade/schema migration and cross-host/node-name
migration remain M7 work. Versions, encryption/checksums, manifest completeness,
destination ownership, capacity and absence of conflicting active state are
validated before modifying a target.

The old source storage shall be unavailable during the final rehearsal. Restore
recreates the recorded datastore/token/configuration, platform and app data, PV
paths/node affinity, ownership/permissions and private-network/CA identity before
writers or routing are resumed. Startup ordering must prevent a restored
Deployment from writing into an empty or wrong directory. The old installation
must not run concurrently with its restored identity.

Acceptance verifies a normal administrator login, history/Secret references,
volume mapping, normal trusted LAN HTTPS, SQLite integrity and exact record/file
content. Imported sessions are revoked and fresh login is required; restoration
shall not revive an old logged-out cookie or expired setup credential. Recorded
root/dedicated-agent PKI permissions and management/application access policies
are checked again.
Intentionally added post-backup writes shall be absent, proving restoration of
the selected recovery point. Later credential revocations require the documented
post-restore credential review; the tool cannot infer external revocation state.

The recovery point is the completed quiesced backup. Recovery time is measured
from restore start to verified management login and app data access; backup size,
maintenance downtime and timings are recorded without inventing an availability
SLA. Dry-run, checksums and archive listing alone do not complete M5.

## Acceptance criteria

All criteria are initially open. The tracking issue records PR, release, source
checks, E2E artifact/digest and native/manual evidence for each completed item.

| ID | Observable completion criterion | Increment |
| --- | --- | --- |
| M5-AC01 | UI/API accept valid new storage, reject invalid/conflicting forms and unsafe mounts; existing null-storage requests and pre-M5 metadata still operate. | A |
| M5-AC02 | SQLite rows and uploaded-file hashes survive image update, restart, stop/start, broker replacement and native host reboot with the expected PVC/PV identity. | A |
| M5-AC03 | Every mutation path enforces replicas 0/1 and `Recreate`; controlled replacement waits for old writers, while normal stateless scale/update remains unchanged. | A |
| M5-AC04 | Retried/lost-response/crashed provisioning reuses one owned claim and frozen storage identity; foreign/missing/replaced resources block safely. Failed rollback/restoration never silently substitutes a volume or reverses app data. | A |
| M5-AC05 | Successful and failed-create app deletion retain data/history and release attachment only after old consumers are absent. | A, B |
| M5-AC06 | A compatible retained volume can be selected in the UI for a new app and yields the original records/files; concurrent attach/delete and stopped-app reuse are refused durably. | B |
| M5-AC07 | Explicit volume deletion requires confirmation/version/ownership checks, rejects live references and verifies reclamation; interruption is safely retried and unrelated data remains untouched. | B |
| M5-AC08 | Normal browser deployment, storage details, retained-volume reuse and deletion work from the Mac over trusted LAN HTTPS; size/quota, downtime and code-vs-data rollback limits are visible. | A, B |
| M5-AC09 | Coordinated backup produces a complete versioned/checksummed encrypted platform/K3s/app/host-identity set after verified quiescence, with an independently verified off-device copy and no secret leakage. | C |
| M5-AC10 | Same-version restore to replacement storage succeeds with the original source unavailable; fresh login, metadata, Secrets, private HTTPS/policies, SQLite integrity, rows/files and the expected recovery point all verify. | C |
| M5-AC11 | Incomplete/corrupt/wrong-version backups, missing key/token, insufficient space, busy or conflicting targets and interrupted maintenance fail safely; measured recovery/downtime and recovery instructions are retained. | C |
| M5-AC12 | Existing PR regression gates and expanded strict E2E pass; each increment has published native evidence and manual acceptance, and the final restore rehearsal and documentation are reviewed before issue completion. | A, B, C |

## Sequential delivery and validation

Only one implementation PR proceeds at a time. Each cycle is implementation and
source verification, administrator review/merge, administrator manual release,
then validation of those unmodified published assets on the Pi. Acceptance from
an earlier source or a source-only test is not a pass for a later release.

| Increment | Reviewable implementation scope | Exit gate |
| --- | --- | --- |
| A — Persistent application | Storage domain/migration/API, deterministic PVC provisioning, frozen identity, chart/worker/drift/recovery changes, minimal create/details UI, reference fixture and native OCI packaging. App deletion retains data; reuse and erasure stay unavailable until B. | AC01–04, retention portion of AC05 and create/details portion of AC08 pass, including native reboot and baseline stateless regressions. |
| B — Retained-volume lifecycle | Volume list/details, verified detach, atomic reuse, durable confirmed deletion, complete browser flow and failure/concurrency coverage. | AC05–08 pass, including actual retained-content reuse and safe reclamation through the published release. |
| C — Backup and restore | One published maintenance entry point, encrypted off-device backup/verify/restore, coordinated writer control, same-version replacement-storage rehearsal and operator/browser instructions. | AC09–12 pass and every earlier criterion retains evidence. Final M5 acceptance is explicit. |

Three implementation PRs are the target division, not a reason to combine an
unreviewably large change. A necessary split preserves the same serial gates and
issue history. The planning PR requires no platform release.

Tests extend the current layout: package-local Go regressions for domain/store/
worker/HTTP/Helm/cluster behavior; `tests/regression/` for maintenance and packaging
guards; chart/OpenAPI checks in `tests/checks/`; and focused helpers under
`tests/e2e/` with a stateful fixture under `tests/e2e/fixtures/`. No parallel runner
or folder of native one-off scripts is added. A restore sandbox may be a dedicated
mode of the same E2E runner when it needs a separate disposable host/cluster.

PR fast checks remain mandatory. Full E2E continues at 02:00 UTC nightly,
workflow dispatch and manual release, with a non-empty suite, zero failures and
zero skips. Each implementation head also receives a linked manual E2E run before
merge. Restore/ownership negative tests use disposable targets and deterministic
fixtures; native Pi tests do not fill its disk or erase unrelated data. Physical
replacement-storage verification remains a distinct native gate.

Existing cross-version installer refusal is not bypassed to test M5. Release
acceptance requires an isolated fresh test installation/boot medium or a
separately approved, inventoried test-only reset. Existing administrator apps
and data are preserved. A source-mounted cluster test cannot be reported as a
published native pass. Unavailable replacement storage blocks final AC10; it is
not converted to a skip or archive-integrity substitute.

## Tracking and completion policy

The issue body maintains one checklist for AC01–12 and one delivery table for
planning/A/B/C. After each PR, release or validation, a dated issue comment records
the exact identity, result, failed observations and next action. Implementation,
source verification, publication, native validation and manual acceptance are
separate states. An item is checked only when its required evidence exists; an
implementation PR does not automatically close the M5 tracker.

The milestone is complete after all criteria pass, final same-version recovery is
demonstrated on replacement storage, docs match the published behavior and the
administrator accepts the outcome. Generic PostgreSQL management, PITR, automatic
database migrations, multi-volume apps, hard disk quotas, CSI/distributed storage,
public routing and platform upgrades are outside this first M5 scope.

## Increment C source progress — 2026-12-12

The C source branch adds `platform-maintenance` backup/verify/restore/resume/abort,
recipient encryption with age, mutation fencing/draining, stopped-writer checks,
private staging, a persistent startup journal, strict payload/identity checks and
guarded same-version restoration with session revocation. Release installation
embeds the helpers and installs systemd interruption conditions. The
[operator guide](user/backup-restore.md) defines commands and supported limits.

The source workflow tests use real K3s for the HTTP fence and an isolated Linux
filesystem/SQLite/age recovery sandbox for backup/restore and process-death
recovery. Native service, physical off-device copy and replacement-media gates
are not inferred from that sandbox. The [source report](../tests/experiments/2026-12-12-m5-c-source.md)
retains the successful complete 38-case run, authenticated artifact digest and
unchanged runtime/test trees in the later documentation commit. AC09–12 require
the later publication/native/manual evidence before acceptance.

## Increment C native progress — 2026-12-13

The [v0.1.19 publication record](../tests/experiments/2026-12-13-v0.1.19-publication.md)
verifies all six assets and 38 release E2E cases without failures, errors or skips.
The [native record](../tests/experiments/2026-12-13-v0.1.19-native.md) accepts AC09:
unmodified published backup exited zero, ciphertext/checksum and actual decryption
were independently verified on the Mac, and the published payload verifier passed.
The private recovery identity remained off-device. An initial SSH transport loss
without an observed command exit is retained separately from the supervised pass.

Actual SIGKILL at copying left no published output. Reboot retained the journal;
both enabled service conditions exited one and blocked writers. Published resume
restored service with original sessions, volume identities, data, Secret bytes and
directory modes intact. Native malformed/corrupt/wrong-version/missing-token/
reserved-path and populated-target/lock refusals passed. Payload size-budget
refusal does not imply a native free-disk-exhaustion experiment.

The prepared USB remains unused as a restore target. AC10 requires physical
removal of the original source storage; AC11 final recovery evidence and AC12
explicit manual acceptance remain open. Post-backup record/file markers were
added and must be absent after actual restore. M5 remains open in issue #31.
