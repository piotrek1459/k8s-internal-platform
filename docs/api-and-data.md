# Application contract, data model, and API

Part of the [application platform plan](app-plan.md). This document defines the
contract between the administrator and the platform: application specifications,
persistence, and the HTTP API. System architecture is described in
[architecture.md](architecture.md); networking and secrets handling are in
[networking-and-security.md](networking-and-security.md); execution and recovery
are in [operations.md](operations.md#deployment-execution-recovery-and-reconciliation).

## Current implementation boundary

The HTTP application profile, durable operations, metadata persistence,
configuration Secrets, private registry credentials, lifecycle, verified recovery
and bounded diagnostics are implemented. The local walkthrough uses Internal
exposure and an anonymous local registry. Home profiles add generated LAN URLs,
protected setup and network policy/status APIs. [Implementation status](status.md)
distinguishes completed core validation from additional source/release/native gates.

The requirements below include planned behavior. New application storage is
published in v0.1.16 with automated Pi and administrator-reported manual acceptance.
Retained-volume management is published in v0.1.17 with automated Pi validation;
administrator B manual acceptance was reported on 2026-12-12. The M5 C
[host backup/restore command](user/backup-restore.md) shipped in v0.1.19,
with native backup/off-device copying and interruption recovery verified.
Physical restore/final acceptance are deferred. Backup/restore has no management API endpoint.
[Scoped automation](user/machine-tokens.md) is implemented in M7 B source.
Production public routing and a durable searchable log archive remain unavailable.
Published v0.2.9 adds [private broker metrics](../observability/README.md). M6 B/C public publication and
internet attachment are deferred. The proposed public capability, exposure
and companion LAN contract is in [the M6 plan](m6-implementation-plan.md#planned-api-and-revision-contract);
those proposed interfaces are not part of the current executable OpenAPI contract.
The endpoint table identifies the implemented subset; executable current commands
are in the [API walkthrough](user/api-reference.md).

## Application contract

### Minimum deployment workflow

The minimum supported workflow consists of:

1. Entry of an image reference.
2. Confirmation of the suggested application name and listening port.
3. Provision of required configuration, where applicable.
4. Selection of an available visibility mode and submission of the deployment.

The platform retains installation-level networking and registry settings.
It provides defaults for deployment resources and health checks. It cannot infer
every application's required secrets, database, data directory, or correct health
endpoint. Image metadata such as `EXPOSE` is only a hint, not proof that a service
is running or published. [Dockerfile reference](https://docs.docker.com/reference/dockerfile/#expose)

### Required and optional input

| Field | Default / behavior |
| --- | --- |
| Name | Editable suggestion derived from the image; uniqueness is validated. |
| Image | Existing OCI image reference; the supplied reference and resolved digest are retained. |
| Registry credential | Optional for public images; selection or creation is required for private images. |
| Container port | Suggestion derived from image metadata where available; confirmation is required. |
| Workload profile | HTTP service first; private TCP service added with stateful support. |
| Exposure | Internal, LAN, or public, depending on installed capabilities. |
| Environment | Optional non-sensitive key/value settings. |
| Secrets | Write-only input or references to stored secret versions. |
| Replicas | One initially; manual changes for supported stateless applications. |
| Resources | Measured source reference profile: 25m/48Mi requests, 250m/128Mi limits for the tested small HTTP workloads. Arbitrary workload sizing and admission policy remain separate; see [evaluation](evaluation.md). |
| Readiness | Optional HTTP path; otherwise a documented TCP readiness fallback. |
| Startup check | Independent optional `health.startupPath`; omitted paths use TCP startup. The current UI supplies only readiness, so startup remains TCP there. |
| Liveness | Configurable in direct chart values; disabled in broker-generated values and not exposed through the current application API. |
| Storage | Accepted A/B provide local-path volumes, replicas 0/1, Recreate, retention/reuse/erasure. Published v0.1.19 verifies coordinated backup and interruption recovery; physical restore/final acceptance remain deferred. |

A compatible application must listen on `0.0.0.0` inside the container, support
the host's Linux CPU architecture, and obtain runtime settings from the configured
environment or files. It should log to stdout/stderr and handle termination.
Supported non-root execution and volume permissions must be documented. Images
requiring unsupported privileges must produce an actionable compatibility error.

The source application chart uses a five-second kubelet-native preStop sleep
within its 30-second termination grace period. The remaining 25 seconds are
available for the application's own graceful shutdown. The native action requires
Kubernetes 1.34+; the pinned reference is K3s 1.36. A finite passing rollout trace
does not guarantee uninterrupted long-lived connections or arbitrary applications.

Registry manifest inspection must precede deployment, including authentication
and architecture validation where possible. Deployment uses an immutable digest
so an existing revision does not change when a tag is reassigned. Unavailable
registry inspection produces a retryable validation error; compatibility remains
unverified until inspection succeeds.
[Kubernetes images](https://kubernetes.io/docs/concepts/containers/images/)

Platform and demonstration images must support `linux/arm64` and `linux/amd64`.
The ARM64 variant covers the reference Pi; the AMD64 variant covers the rented
server target. The Pi deployment requires native ARM64 images.
[Docker multi-platform builds](https://docs.docker.com/build/building/multi-platform/)

### Health and status

The model distinguishes the following state categories. Operation/workload
observations are implemented; detailed exposure/TLS/reachability states are
planned. Implemented workload status uses camelCase in API responses:

- **Operation:** queued, running, recovering, succeeded, failed, or needs attention
  (`NeedsAttention` in the state model; `needs_attention` in JSON).
- **Workload:** deploying, updating, ready, degraded, stopped, failed, or unknown.
- **Exposure:** not requested, waiting for configuration, route ready, TLS ready,
  verified reachable, or verification failed.

A successful Helm command or a running pod is not sufficient proof that the
application can serve a request. Readiness evaluation includes desired versus
ready replicas, rollout generation, and service endpoints. Status includes an
observation timestamp and an explicit stale indication when the Kubernetes API
cannot be reached.

`NeedsAttention` is a durable, nonterminal operation state for unverified recovery
or ambiguous cluster state. The application retains its active operation reference,
and conflicting mutations return `409` until a documented recovery procedure
verifies the resulting cluster state. A failed deployment attempt remains recorded
as a failed revision even while its operation requires recovery. The same rule
applies to failed compensation during normal execution and to recovery after a
broker restart.

Current source verifies the complete managed field/resource set, including absence
of a canonical route for Internal exposure. A supported retry for an already failed
candidate restores the previous successful snapshot under the same operation and
application-version guard; it preserves the failed snapshot instead of executing
it again. Pending/unknown Helm state remains blocked. These additional failure
paths have disposable-cluster evidence and published native v0.1.10 acceptance;
[report](../tests/experiments/2026-11-25-v0.1.10-native.md).

Explicit deletion can supersede a blocked initial create when no successful
predecessor exists. This version-guarded transaction retains the failed candidate
and frozen evidence and transfers the lock to tracked cleanup; it does not unlock
the application for another deployment. Running work and unresolved updates retain
the ordinary conflict policy.

Readiness controls whether a pod receives service traffic; liveness can restart
the container. A startup probe can protect slow startup from premature health
failures. A TCP readiness fallback proves less than an application-specific HTTP
check. [Kubernetes probe behavior](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-probes/)

### Scaling and persistent storage

Stateless applications support manual replica changes, including zero. Zero means
**Stopped**; automatic scale-to-zero and wake-on-request are outside this scope.
The backend observes requested and ready counts. Detail rendering and actionable
UI errors have core contract/browser acceptance recorded in [status.md](status.md).
Additional replicas on a single host do not increase hardware capacity or
provide protection against host failure.

Applications sharing local files, in-memory sessions, or background task ownership
need an application-level scaling design. The UI must not imply that any image
can safely run with several copies.

New-volume application persistence is published in v0.1.16 (increment A);
automated Pi and administrator-reported manual acceptance passed.
Retained-volume reuse/erasure is published in v0.1.17 and passed automated Pi
validation; administrator B manual acceptance was reported on 2026-12-12. Coordinated
backup/off-device copying and interruption recovery passed published v0.1.19;
physical restore and final acceptance are deferred. The
[M5 implementation plan](m5-implementation-plan.md) and
[issue #31](https://github.com/piotrek1459/k8s-internal-platform/issues/31) define
the SQLite/upload reference, sequential delivery and acceptance. Published A/B have the following boundaries:

- Replica counts are restricted to zero or one, with `Recreate` updates and a
  visible indication of expected downtime.
- One PVC, one mount path, and the tested local storage class are supported.
- The PVC remains outside the workload Helm release and is retained on application deletion.
- Source B: explicit reuse through `storage.existingVolumeId` during application
  creation. Validation covers ownership, storage class, mount path, and absence of
  an existing application association; concurrent attachment to two application
  records is prohibited.
- Published A retains volume metadata on the deleted application. Published B adds
  a separate retained-volume screen with association history.
- Source B: volume deletion is a separate operation requiring an in-use check and explicit confirmation.
- Resizing, storage-class migration, and distributed storage are deferred.
- Rollback documentation states that code rollback does not reverse file changes
  or database migrations.

`ReadWriteOnce` is a single-node access mode, not a guarantee of one pod writing.
The platform enforces the one-instance rule. Local-path data remains on its node;
it is not replicated storage. [Kubernetes persistent volumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/),
[K3s storage](https://docs.k3s.io/add-ons/storage)

The default local-path provisioner does not enforce the requested PVC size as a
capacity limit. Requested capacity and measured usage must be distinguished, with
the shared disk limit visible. Hard per-application disk quotas are outside the first
release. [Local-path provisioner limitations](https://github.com/rancher/local-path-provisioner#cons)

If a future application requires PostgreSQL, it is introduced as an explicitly configured
private dependency using the persistent profile or a documented external service.
Its credentials, backups, and migration procedure must be defined. This does not require
building a general managed-database product.

## Platform data model and traceability

SQLite is the implemented metadata database because one broker instance serves
one administrator. Migrations, transactions, foreign keys and a metadata PVC
exist. Coordinated backups have native coverage. Physical restore remains pending. The broker
is restricted to one replica; additional replicas require a revised coordination
and storage design.

| Entity | Important data |
| --- | --- |
| Administrator | ID, password hash, creation/change timestamps. |
| Session | Hashed session identifier, administrator ID, expiry/revocation data. |
| Machine token | Unique SHA-256 hash of a random credential, label, one app and repository, read/deploy scope, issuer, creation, expiry and revocation timestamps. Only the creation response includes the raw value. |
| Application | Stable ID/name, optimistic version, effective desired revision, last successful revision, durable active operation reference, deletion state. |
| Application revision | Requested candidate, frozen image/Secret references, chart version/content digest, canonical values hash, actor/time and result. Execution records the frozen identity before apply. |
| Operation | Application/type, source and target revision, durable state/stage, idempotency key and request hash, timestamps/deadline, recovery outcome. |
| Operation event | Ordered progress entries with sanitized diagnostics and request correlation. |
| Audit event | Actor, action, target, time, outcome, request/operation ID, safe configuration diff. |
| Registry credential metadata | ID, registry, label, username and Kubernetes Secret reference. Passwords remain in Kubernetes; inspection and guarded usage are implemented. Creation does not claim credential verification. |
| Secret metadata | Owner, name/key metadata, immutable Kubernetes Secret reference/version and durable deletion reservation; no plaintext value. |
| Volume | Persisted creation intent, app association, requested size/mount, PVC/PV identity and retained state. v0.1.16 supports new volumes through app APIs; v0.1.17 adds list/reuse/erasure APIs and persistent association/deletion records; automated Pi validation passed and administrator B manual acceptance was reported on 2026-12-12. |
| Settings (planned API) | A placeholder schema table exists; no settings endpoints are registered. |

Audit data answers **who requested what and when**. Operation history records
what the platform did. Application logs show what the workload emitted. Metrics
measure behavior over time. Distributed traces are a separate optional capability;
a database audit trail does not require a tracing stack.

Configuration snapshots and history are stored in SQLite. Kubernetes and Helm
provide the observed runtime state. Cached status must include `observedAt` and
must not be presented as fresh while the cluster is unavailable.

Automated retention is not implemented. Required retention bounds shall apply
to stored operation details and revision history. Versions
required for supported rollback remain available, and the retention period must
be documented. Nonterminal operations and their recovery dependencies must not be
removed by retention. The local audit table provides traceability; it is not
tamper-proof against the machine administrator.

Versioned immutable application secrets and their metadata APIs belong to M2,
before private-image deployment and configuration rollback in M3/M4. Application
volumes belong to M5. The broker's own persistent SQLite volume belongs to M2 and
is independent of optional application-volume support.

## API contract

The API uses JSON under `/api/v1`, with health probes outside that prefix.
`api/openapi.yaml` describes the implemented core/lifecycle surface and documented
response contract. Frontend types are currently maintained manually. Known wire
response mismatches are recorded in [status.md](status.md).

The table combines implemented endpoints and planned extensions. Availability is
explicit; planned rows are not callable interfaces.

### Endpoints

| Method and path | Purpose | Availability |
| --- | --- | --- |
| `GET /healthz` | Process health, without sensitive information. | Implemented |
| `GET /readyz` | API readiness, with cluster connectivity reported separately. | Implemented; cluster reported separately |
| `GET /api/v1/setup/status` | Availability of initial administrator setup. | Implemented |
| `POST /api/v1/setup` | Administrator creation using the single-use bootstrap token. | Implemented |
| `POST /api/v1/auth/session` | Authentication and session creation. | Implemented |
| `DELETE /api/v1/auth/session` | Current session revocation. | Implemented |
| `GET /api/v1/auth/me` | Current administrator/session summary. | Implemented |
| `GET /api/v1/tokens` | Machine-token availability and metadata. | Administrator |
| `POST /api/v1/tokens` | Issue an app-scoped token and display the value once. | Administrator |
| `DELETE /api/v1/tokens/{id}` | Revoke a token. | Administrator |
| `GET /api/v1/automation/apps/{id}` | App version and active operation ID. | Read or deploy bearer |
| `POST /api/v1/automation/apps/{id}/deployments` | Digest-only update within the bound repository. | Deploy bearer |
| `GET /api/v1/automation/apps/{id}/operations/{operation}` | Scoped operation state and stage. | Read or deploy bearer |
| `GET /api/v1/system` | Version, host architecture, configured capability names and cluster reachability. | Version, architecture, cluster reachability and capability names; capacity planned |
| `GET /api/v1/connection` and `GET /ca.crt` | Public profile/URL and home HTTPS CA identity/download; no setup credential. | Implemented for device enrollment |
| `GET /api/v1/network` | Home configuration, versioned policy and separate host observation. | Implemented; administrator session required |
| `PUT /api/v1/network` | Independent source CIDRs with CAS and actual-client self-lockout checks. | Implemented for home profiles; application links wait for gateway acknowledgement |
| `GET /api/v1/settings` | Supported non-secret platform settings. | Planned |
| `PATCH /api/v1/settings` | Supported preference changes; host-level changes remain in installer tooling. | Planned |
| `POST /api/v1/images/inspect` | Image/credential inspection, reporting architecture, digest, and suggested ports. | Implemented for anonymous and stored private credentials |
| `GET /api/v1/apps` | Paginated applications with summarized status. | Implemented |
| `POST /api/v1/apps` | Persistence of application intent and queued installation. | Implemented for stateless HTTP |
| `GET /api/v1/apps/{id}` | Observed status, desired/successful revision IDs, active operation, and version. | Implemented with camelCase status; a complete configuration read/editor remains planned |
| `PATCH /api/v1/apps/{id}` | Image/configuration/resources/exposure/replica change. | Implemented for supported fields |
| `POST /api/v1/apps/{id}/restart` | Queued restart through a chart revision. | Implemented with a stable per-operation restart token |
| `POST /api/v1/apps/{id}/reapply` | Explicit restoration of managed resources from the recorded specification/digest after drift. | Implemented; Service restoration covered by real-cluster E2E |
| `GET /api/v1/apps/{id}/revisions` | Revision history and rollback eligibility. | Implemented |
| `POST /api/v1/apps/{id}/rollback` | Queued restoration of a selected revision. | Frozen chart/values identity verified; unavailable historical chart artifacts are refused |
| `DELETE /api/v1/apps/{id}` | Queued workload deletion with history retention. | Includes explicit removal of a blocked first create with no successful predecessor |
| `POST /api/v1/apps/{id}/recover` | Version-guarded retry of the existing blocked operation. | Implemented; ambiguous/pending state remains blocked |
| `GET /api/v1/apps/{id}/logs` | Bounded recent application-container logs, optionally an owned Pod/previous instance. | Implemented with UID-chain verification, masking, deadlines and limits |
| `GET /api/v1/apps/{id}/events` | Bounded retained workload events, separate from operation progress. | Implemented with current-owned-UID filtering and masking |
| `GET /api/v1/apps/{id}/drift` | Read-only workload/route differences against frozen desired intent. | Implemented; field paths only, no automatic overwrite |
| `GET /api/v1/operations/{id}` | Durable progress, outcome, and recovery details. | Implemented |
| `GET /api/v1/audit-events` | Paginated administrator action history. | Planned |
| `GET /api/v1/registry-credentials` | Credential metadata and usage, never passwords/tokens. | Metadata only |
| `POST /api/v1/registry-credentials` | Write-only Kubernetes authentication Secret and metadata creation. | Implemented; password stored only in Kubernetes |
| `PUT /api/v1/registry-credentials/{id}` | Credential rotation with reference-aware behavior. | Planned |
| `DELETE /api/v1/registry-credentials/{id}` | Delete credential metadata and its Kubernetes Secret. | Implemented with active/rollback reference guards and retryable deletion |
| `GET /api/v1/secrets` | Secret metadata; values are never returned. | Implemented |
| `POST /api/v1/secrets` | Versioned secret creation before use in an application. | Implemented; single value key |
| `POST /api/v1/secrets/{id}/versions` | Creation of an immutable replacement secret version. | Implemented |
| `DELETE /api/v1/secrets/{id}` | Remove recorded Kubernetes versions and metadata after verifying live references. | Released from v0.1.6; published v0.1.7 native cleanup/retry passed with UID/ownership guards and retained metadata/session/PVC evidence |
| `GET /api/v1/volumes` | Attached/retained volumes and deletion tombstones, with recorded identity and association history. | Published v0.1.17; automated Pi passed; B manual pending |
| `GET /api/v1/volumes/{id}` | Volume details and durable deletion status. | Published v0.1.17; automated Pi passed; B manual pending |
| `DELETE /api/v1/volumes/{id}` | Versioned, named confirmation; durable reservation and asynchronous verified reclamation. | Published v0.1.17; automated Pi passed; B manual pending |
| `GET /metrics` | Prometheus text with API latency, operation duration and active work. | Available from v0.2.9. Administrator session only, outside `/api/v1`. |
| `GET /internal/metrics` | [Collector-only metrics](../observability/private-profile.md#collection-and-interpretation) with aggregate workload and host measurements. | M8 C source. Exact in-cluster Service hostname and dedicated scrape credential required. No administrator session or deployment token is accepted. |

Secrets created during an abandoned form submission require visible unused status
and reference-aware cleanup. Operation payloads must not contain plaintext secret
values. Arbitrary exec, kubectl, manifest upload, and operation cancellation
endpoints are outside the first release.

### Request and response conventions

- All management endpoints require authentication except minimal health/setup
  status and the credential-protected setup/session entry points.
- Server-side sessions use HttpOnly cookies, a SameSite policy, CSRF defenses,
  expiry and revocation. HTTPS requires Secure cookies. The optional `home-http`
  profile permits unencrypted LAN management on a trusted network.
- Automation accepts one bearer without cookies. Home HTTP disables issuance
  and bearer authentication. The broker rechecks scope, expiry and revocation
  inside the admission transaction before handling an idempotent retry.
  Deployment changes only the digest on the most recent successful spec.
  Revision history records `machine:<token ID>` as the actor. Revocation
  prevents new requests while the worker completes already accepted work.
- Lifecycle mutations require `Idempotency-Key`. The same key/body returns the
  original result; the same key with different input returns a conflict.
- Application detail responses include an ETag. Current mutations of an existing
  application require its integer `version` in the JSON body; the handler does
  not enforce `If-Match`. This includes rollback, restart, reapply and deletion.
- Cookie-authenticated mutations require `X-Requested-With`. Setup additionally
  requires a bearer bootstrap token; login uses the administrator password.
- Accepted changes are persisted before `202 Accepted` and an operation URL are returned.
  The request's disconnection must not cancel an accepted deployment.
- Status codes are `400` for malformed input, `401/403` for access errors, `404` for missing
  resources, `409` for conflicting active work, `412` for a stale version, and
  `422` for an unsupported specification. `503` indicates temporarily unavailable
  dependencies before acceptance; failures after acceptance are recorded on the operation.
- `409` also applies when `NeedsAttention` retains the application's active operation.
  Timeout, process restart, and an unsuccessful recovery attempt do not release this block.
- Request sizes, registry calls, log reads, query ranges, and list pagination are bounded.
- Error responses include stable codes, readable messages, affected fields, and request IDs.

### Example: create an application

The image, hostnames, IDs, and resource numbers below are illustrative. Resource
defaults must be measured on the reference host before being adopted.

```http
POST /api/v1/apps
Content-Type: application/json
Idempotency-Key: deploy-notes-001
X-Requested-With: XMLHttpRequest
```

```json
{
  "name": "notes",
  "image": "ghcr.io/example/notes:1.0.0",
  "containerPort": 8080,
  "profile": "http",
  "replicas": 1,
  "environment": {"APP_ENV": "production"},
  "secretRefs": [
    {"environmentVariable": "APP_SECRET", "secretId": "sec_01", "version": 1}
  ],
  "resources": {
    "cpuRequest": "100m",
    "cpuLimit": "500m",
    "memoryRequest": "128Mi",
    "memoryLimit": "256Mi"
  },
  "health": {"readinessPath": "/readyz"},
  "exposure": {"mode": "internal"},
  "storage": null
}
```

```http
HTTP/1.1 202 Accepted
Location: /api/v1/operations/op_01
```

```json
{
  "applicationId": "app_01",
  "operationId": "op_01",
  "state": "queued"
}
```

The example requires an authenticated session and an already-created `sec_01`
version 1; it is a schema illustration rather than an executable deployment.
The [API walkthrough](user/api-reference.md) supplies a reproducible local example.
The worker records the execution image digest and Secret references before a
mutation, including chart version, embedded chart digest and canonical values hash.
Private credentials are resolved from registry-scoped Kubernetes pull Secrets.
A changed chart artifact is refused rather than substituted during rollback.

Image inspection in the form is an advisory preview unless the client submits the
resolved `image@sha256:...` reference. The actual execution digest is displayed
after the worker freezes it. Only initial creation, a changed image selection, or an explicit
request to resolve that image again can select a new digest.

In v0.1.16 (increment A), `storage` accepts a new-volume specification such
as `{"size":"1Gi","mountPath":"/data"}`. A future reuse specification is
`{"existingVolumeId":"vol_01","mountPath":"/data"}`. The server rejects both
forms being supplied together. Increment A accepts the new-volume form;
`existingVolumeId` remains unsupported (422) in published v0.1.16. Source increment
B resolves and exclusively reserves compatible retained storage in the same
transaction as app/operation acceptance. In-place storage
replacement/removal is rejected; lifecycle actions preserve the same claim UID.
The target existing-volume attachment requires the
single-instance persistent profile and an unused compatible retained volume.

### Example: scale or update through the same mutation path

```http
PATCH /api/v1/apps/app_01
Content-Type: application/json
Idempotency-Key: scale-notes-002
X-Requested-With: XMLHttpRequest
```

```json
{"version": 3, "replicas": 2}
```

Changing `image` uses this same endpoint. Both actions create a revision and an
operation, pass through Helm, and update the configuration used by later upgrades.
Direct scaling through Kubernetes without updating Helm values is unsupported.

### Example: observed state during an update

This illustrates the current camelCase status wire shape. Revision
references are opaque IDs, not Helm or software version numbers. TLS and external
reachability fields are not currently returned.

```json
{
  "id": "app_01",
  "version": 4,
  "desiredRevision": "rev_04",
  "lastSuccessfulRevision": "rev_03",
  "activeOperationId": "op_02",
  "status": {
    "phase": "updating",
    "desiredReplicas": 2,
    "readyReplicas": 1,
    "workloadReady": false,
    "routeReady": true,
    "observedGeneration": 4,
    "observedAt": "2026-11-08T12:00:00Z",
    "stale": false
  }
}
```

Example failure body: `{"error":{"code":"IMAGE_ARCH_UNSUPPORTED","message":
"This image has no linux/arm64 variant.","field":"image","requestId":"req_01"}}`.
