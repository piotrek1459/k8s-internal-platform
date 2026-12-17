# Private broker metrics

The lightweight installation serves three metric families on the existing
management listener. There is no extra port, controller or volume. The broker
also provides [bounded application logs, events and drift checks](../docs/user/api-reference.md#application-diagnostics).
[Issue #55](https://github.com/piotrek1459/k8s-internal-platform/issues/55)
tracks M8. This first increment requires a build containing the metrics change.
Published v0.2.8 predates it.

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
| A · lightweight baseline | Validate private access, terminal accounting, restart semantics and the [host sampling protocol](../tests/evaluation/README.md#lightweight-host-baseline) on the published build. |
| B · safe maintenance | Prove ownership checks for optional controllers and volumes, capacity limits, retention, fencing, backup, restore, upgrades and cleanup. Reject unowned objects and unexpected drift. |
| C · optional monitoring | Add private Prometheus, Grafana, Loki and Alloy, narrowly scoped collection credentials, bounded resources, dashboards and alerts. Exercise log redaction and retention. |
| D · evaluation | Compare matched idle and loaded trials on the Pi. Record deployment failures, resource pressure, alert recovery and the extended operator walkthrough. |

The full profile remains disabled. Existing maintenance checks assume the
current set of writers and storage. Installing additional controllers by hand
would invalidate that assumption. A future automated collector needs its own
limited access mechanism. Administrator sessions remain interactive.
