# Private broker metrics

The lightweight installation serves three metric families on the existing
management listener. There is no extra port, controller or volume. The broker
also provides [bounded application logs, events and drift checks](../docs/user/api-reference.md#application-diagnostics).
[Issue #55](https://github.com/piotrek1459/k8s-internal-platform/issues/55)
tracks M8. [Published v0.2.9](../tests/experiments/2026-12-17-v0.2.9-native.md)
passed the release suite and a reference Pi upgrade, trusted browser checks
and three idle measurements. [v0.2.10](../tests/experiments/2026-12-17-v0.2.10-native.md)
passed the maintenance checks and a lightweight Pi upgrade. [v0.2.11](../tests/experiments/2026-12-18-v0.2.11-native.md)
adds the four private products and preserves the lightweight default. The
[private monitoring guide](private-profile.md) covers the opt-in products,
operator access, retention, alert responses and removal.

## Inspect a deployment

1. Sign in to the **management** UI over private HTTPS or a loopback SSH forward.
   Open `/metrics` on the same origin in a second tab. For example, a local
   management UI on `http://127.0.0.1:8080/` serves
   `http://127.0.0.1:8080/metrics`. Keep the existing hostname and port.
2. Find `kip_operation_duration_seconds_count{action="create",outcome="succeeded"}`.
   Record its value. Leave this tab open.
3. In the UI, [create a disposable application](../tests/manual/README.md).
   Wait for the operation to succeed. Refresh the metrics tab. With no other
   creates or broker restarts, the count increases by one. A submitted request
   can receive HTTP 202 well before this happens.
4. Delete the disposable application through the UI and wait for success.
   Refresh again and check the corresponding `action="delete"` count.
   Opening `/metrics` in a signed-out private window should return HTTP 401.

For CLI inspection, use the session and variable definitions from the
[API walkthrough](../docs/user/api-reference.md#1-start-the-platform-and-establish-shell-helpers)
after login. This example keeps the session cookie in the private curl jar.

```bash
curl --fail-with-body --silent --show-error --cookie "$PLATFORM_COOKIES" \
  "${PLATFORM_API%/api/v1}/metrics" |
  grep -E '^kip_(api_request_duration_seconds_count|operation_duration_seconds_count|active_operations)'
```

Access requires an administrator session. A bearer token, including one mixed
with a session, returns 401. Home host and origin restrictions still apply.
A failed active-operation query returns a redacted 503. Check broker and
SQLite availability before interpreting a missing response. Use a private
management path and keep cookies out of scripts, dashboards and CI.

## Interpret the samples

The endpoint uses [Prometheus text format 0.0.4](https://prometheus.io/docs/instrumenting/exposition_formats/).
All 260 series exist at startup. The broker uses only the fixed labels below
and histogram upper bounds. It never labels a sample with a URL, application,
request, user, image, error message or credential.

| Family | Label values | Interpretation |
| --- | --- | --- |
| `kip_api_request_duration_seconds` | `class` = `2xx`, `3xx`, `4xx`, `5xx` | Time in the broker for completed `/api/v1/` requests, including authentication and maintenance refusals. UI assets, health checks and metrics requests are excluded. |
| `kip_operation_duration_seconds` | `action` = `create`, `update`, `restart`, `reapply`, `rollback`, `delete`. `outcome` = `succeeded` or `failed`. | Wall-clock time from durable admission through the final state transition, including queueing, retries, recovery and time awaiting attention. Scaling uses `update`. |
| `kip_active_operations` | `state` = `queued`, `running`, `recovering`, `needs_attention` | Current number of nonterminal operations from SQLite. A blocked operation can stay here until recovery or an allowed removal. |

Histogram `_count` gives the number of observations. `_sum` gives elapsed
seconds. Each `_bucket{le="…"}` is cumulative and includes its upper bound.
The `+Inf` bucket includes every observation. Four response classes and
twelve action/outcome pairs each have 14 buckets, a sum and a count.
Four gauges complete the set.

A failed update that restores the prior revision adds one failed update. A
blocked first deployment removed by the administrator adds a failed create
when deletion is accepted, then a delete when that operation finishes.
An idempotent retry is another HTTP request and reuses the original operation.

Histograms start from zero after broker replacement. The gauges are read on
each request and survive replacement through SQLite. The reads and in-memory
snapshot can straddle a concurrent commit. A crash between commit and
observation can lose a sample. Clock corrections can affect operation times,
with negative durations clamped to zero. Use durable operation history for an
individual deployment or an audit.

## M8 delivery order

| Increment | Deliverable and release check |
| --- | --- |
| A · lightweight baseline | Accepted on v0.2.9. Private access, terminal accounting, restart semantics and the [host sampling protocol](../tests/evaluation/README.md#lightweight-host-baseline) passed. |
| B · safe maintenance | The [v0.2.10 installer](../tests/experiments/2026-12-17-v0.2.10-native.md) passed the lifecycle and recovery fixtures and a lightweight Pi upgrade from v0.2.9. |
| C · optional monitoring | [Source checks](../tests/experiments/2026-12-17-m8-c-source.md) and [v0.2.11 Pi validation](../tests/experiments/2026-12-18-v0.2.11-native.md) cover scoped collection, dashboards, log filtering, rule replay and live failed updates. The initial Grafana pull involved manual assistance. |
| D · evaluation | The [paired protocol](../tests/evaluation/README.md#paired-monitoring-comparison) measures overhead with the same applications. The administrator [confirmed the walkthrough](../tests/experiments/2026-12-18-v0.2.11-native.md#operator-acceptance) on 2026-12-18, completing M8. |

## Monitoring maintenance

The [operator commands](private-profile.md#enable-on-the-server) share the
maintenance lock with backup, restore and upgrade. A lightweight installation
has no `observability` namespace or monitoring receipt. Creating that namespace
by hand blocks provisioning and maintenance. An unfinished change keeps a
private `monitoring.pending.json` until the resources are accounted for.
Collection credentials are separate from administrator sessions.

### Ownership and storage

A private, root-owned `monitoring.json` in the installation state directory
binds the installation ID to a namespace UID, four Deployment UIDs, two pairs
of PVC and PV UIDs and fingerprints of the admitted configuration. The file
must be a regular file with mode `0600` and one link. Maintenance never creates
a receipt from discovered resources. Recreating an object under its old name
changes its UID and requires investigation.

| Workload | Desired state | Storage retained at the recovery point |
| --- | --- | --- |
| Prometheus | One `Recreate` Deployment | `prometheus-data`, 1 GiB |
| Loki | One `Recreate` Deployment | `loki-data`, 1 GiB |
| Grafana | One `Recreate` Deployment | Provisioned configuration in cluster state |
| Alloy | One `Recreate` Deployment | Provisioned configuration in cluster state |

The [validator](../installer/monitoring.py) checks digest-pinned images,
single-node writer ownership, ReplicaSet and Pod owner references, permitted
supporting objects and ClusterIP-only Services. Supporting objects include
component configuration, credentials, service accounts, namespace RBAC and
network policies. Their fingerprints enter the receipt. Secret contents stay
in encrypted recovery material. The built-in default service account and
namespace root CA ConfigMap are exempt from the component inventory.

Each bound `ReadWriteOnce` claim must map to its recorded local-path PV and
canonical directory. The 1 GiB request per claim is a scheduling value.
Local-path permits growth beyond it. Maintenance measures logical file bytes
before fencing and again during cold capture. A store above 1 GiB blocks
capture or import. The existing staging checks also apply. A fresh restore
requires more than 2 GiB plus 128 MiB free on the store filesystem and
refuses an occupied destination. Runtime retention, compaction and disk
pressure alerts require component configuration and testing in C.

### Writer lifecycle

1. **Check ownership before interruption.** An unexpected workload, changed
   fingerprint, missing volume or unrecorded profile blocks preparation.
   A second inventory after the broker fence must match the initial receipt.
2. **Stop writers.** Alloy and Grafana stop before Loki and Prometheus.
   Each change checks the current UID, specification and resource version.
   Pod deletion and zero replicas are verified before stopping K3s.
3. **Capture the recovery point.** [Backup](../docs/user/backup-restore.md)
   retains both stores, the host receipt and cluster state. The
   [upgrade transaction](../docs/user/platform-upgrades.md) also preserves
   workload images, verifies the held profile and compares cold file hashes.
   The restore verifier checks the receipt and both store roots before replacement.
4. **Resume.** Original applications and management services start first.
   Prometheus and Loki precede Grafana and Alloy. Resumption accepts a partially
   completed rollout with zero or one replica per owned writer. Any identity or
   configuration drift stops the operation. Completion retains the volumes and
   removes private temporary staging through the existing cleanup path.

If a check fails, inspect `sudo platform-maintenance status` or
`sudo platform-upgrade status` for the active transaction. Preserve the journal
and encrypted copy. Investigate the original resources and capacity before
following the corresponding recovery guide. Deleting a receipt, relabelling a
foreign object or editing the journal bypasses the intended ownership model.

The [real-cluster fixture](../tests/e2e/monitoring_lifecycle.py) uses four small
HTTP workloads to exercise these boundaries. The [Linux recovery fixtures](../tests/e2e/fixtures/maintenance/)
verify encrypted files and interrupted recovery. The [product workflow](../tests/e2e/monitoring_products.py)
separately starts the pinned images and checks private collection, retention
configuration, rule transitions, dashboard provisioning, restart persistence
and safe removal. Paired Pi overhead measurements remain open.
