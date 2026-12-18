# Private monitoring on one K3s node

The full profile is opt-in from [v0.2.11](../tests/experiments/2026-12-18-v0.2.11-native.md).
A default installation has no monitoring workloads. Upgrading a lightweight
installation keeps it lightweight. If monitoring is already healthy, continue
with [Grafana access](#open-grafana-from-a-workstation) or the
[operator walkthrough](../tests/manual/m8-monitoring.md).

## Enable on the server

Use a dedicated, installer-managed node. Complete platform setup first.
The installer checks for at least 2 GiB of available memory and 8 GiB of
free space on local storage. The first activation pulls four immutable
image references from Docker Hub. The monitoring images are separate from
the six OCI archives supplied in the platform bundle. A working K3s network
policy controller, DNS and local-path provisioner are required.

```bash
sudo platform-maintenance monitoring --help
sudo platform-maintenance monitoring status
sudo platform-maintenance monitoring enable
sudo platform-maintenance monitoring status
```

An unused installation returns `disabled`. After provisioning, the expected
state is `enabled` with `healthy` set to `true` and four names in `ready`.
This reports Deployment readiness. Verify data flow in Grafana as described
below. Repeating `enable` checks the current installation and keeps both
credentials and stored data. The command never adopts an existing namespace.

If readiness fails, inspect the Pods and recent events on the server.

```bash
sudo kubectl --kubeconfig=/etc/rancher/k3s/k3s.yaml -n observability get pods,pvc
sudo kubectl --kubeconfig=/etc/rancher/k3s/k3s.yaml -n observability get events --sort-by=.lastTimestamp
```

For `ImagePullBackOff`, inspect the event reason. On the reference Pi the
registry download host intermittently failed DNS resolution. Verify outbound
DNS and HTTPS from the node and allow kubelet retries while the enable command
is running. Readiness has a 480-second deadline. A completed command with
state `creating` still requires operator attention. Follow the
[removal procedure](#remove-or-recover-the-profile) before starting a new attempt.
Keep the pinned digests intact.

## Open Grafana from a workstation

Grafana listens only on the Pod's loopback interface. It has no Service,
Ingress, host port, LAN route or public route. An SSH session and Kubernetes
port-forward give an operator temporary access. On the workstation, replace
the example login with the server's SSH login and leave the terminal open.

```bash
PI_SSH='user@server.local'
ssh -t -o ExitOnForwardFailure=yes -L 127.0.0.1:3000:127.0.0.1:3000 "$PI_SSH" \
  'sudo kubectl --kubeconfig=/etc/rancher/k3s/k3s.yaml -n observability port-forward --address 127.0.0.1 deployment/grafana 3000:3000'
```

In a private terminal on the server, display the generated Grafana login.

```bash
sudo platform-maintenance monitoring credentials
```

1. Open [Grafana on this workstation](http://127.0.0.1:3000/). Use the
   generated Grafana credentials. Keep that terminal output out of logs,
   screenshots and issue reports. The platform administrator password and
   application deployment tokens have no role in this login.
2. Open **Dashboards** → **Platform operations**. Set the time window to
   **Last 15 minutes**. **Scrape health** should reach 1 after the first
   scrape. Host memory, CPU and free disk should appear after a few scrapes.
3. In the regular platform UI, follow the [disposable application walkthrough](../tests/manual/m8-monitoring.md#2-deploy-and-update-one-app).
   Wait for deployment success and refresh Grafana. Check **Ready and desired
   replicas**, **Deployment outcomes**, **Operation duration** and
   **Operation summaries**. A rate or quantile may be empty until enough
   samples and a completed operation exist. A missing value does not mean zero.
4. Delete the disposable application through the platform UI. Confirm that
   replicas return to the initial counts. Sign out of Grafana and stop the
   forward with Ctrl+C. A Pod replacement requires a new forward.

Grafana provisions both data sources and the dashboard at each start.
Its local database is temporary. Dashboard edits, extra accounts, password
changes made in the UI and browser sessions may disappear on replacement.
The generated credentials remain in a Kubernetes Secret. To rotate the initial
login, remove and recreate the profile after preserving any required history.

## Collection and interpretation

| Source | Behavior |
| --- | --- |
| Prometheus | Every 15 seconds, a dedicated random bearer credential authorizes only `GET /internal/metrics` on the broker's in-cluster Service hostname. The collector reads the [260 administrator metric series](README.md#interpret-the-samples) and nine aggregate workload and host series. |
| Broker | A namespaced Role allows only `get` on the immutable `observability/prometheus` ConfigMap. It contains the SHA-256 verifier. The broker cannot read monitoring Secrets. The broker rejects mixed browser credentials, forwarded requests and ordinary machine tokens on the collector route. |
| Workload gauges | Desired and Ready replicas are sums across owned application Deployments. Restart counts cover current Pods whose owner chain matches an owned Deployment. Replacing a Pod can lower the count. Incomplete inventories fail the scrape. |
| Host gauges and counters | CPU busy time excludes idle and I/O wait. Linux memory availability comes from `/proc/meminfo`. Storage reflects free space available on the metadata filesystem. These are aggregate, single-node measurements. |
| Alloy and Loki | A successful authorized scrape enables log forwarding for 45 seconds. The broker sends only an allowlisted action and terminal outcome. Alloy filters the job, labels and line shape before delivery. No raw application output, command line, arbitrary error text, application identifier or request body enters this stream. |

The operation stream is best effort. A full 32-entry queue, collector outage,
broker replacement or expired scrape window can drop events. SQLite operation
history remains the durable record. Use the existing authenticated diagnostics
for [bounded application logs](../docs/user/api-reference.md#application-diagnostics).
Prometheus and Loki are private ClusterIP services. Network policies permit
only the intended Pod flows and DNS. Cluster administrators and processes with
host privileges remain trusted. No monitoring Pod mounts a service-account
token or a host directory. The private network and cluster access controls
protect internal HTTP traffic. The profile does not implement mutual TLS.

## Capacity and retention

| Component | Pinned release | CPU request / limit | Memory request / limit | Data |
| --- | --- | --- | --- | --- |
| Prometheus | 3.17.0 | 50m / 500m | 96 / 384 MiB | 1 GiB claim, 24 hours or 512 MiB of retained blocks |
| Loki | 3.7.11 | 50m / 500m | 96 / 384 MiB | 1 GiB claim, 24-hour retention, single-replica filesystem storage |
| Grafana | 13.4.0 | 50m / 500m | 96 / 384 MiB | Provisioned dashboard and data sources, temporary local database |
| Alloy | 1.23.0 | 50m / 500m | 96 / 192 MiB | Temporary collector state |

The [resource definitions](../installer/monitoring_profile.py) pin multi-platform
image digests. The aggregate request is 200m CPU and 384 MiB of memory.
On the reference Pi each admitted Pod also requested 256 MiB of ephemeral
storage, equal to its limit. The two persistent claims are separate.
The [paired Pi measurements](../tests/experiments/2026-12-18-v0.2.11-native.md)
report actual whole-host use and the limits of short sampling windows.

[Prometheus retention](https://prometheus.io/docs/prometheus/latest/storage/)
does not immediately reclaim head or write-ahead log space.
[Loki compaction](https://grafana.com/docs/loki/latest/operations/storage/retention/)
runs every ten minutes with a 30-minute deletion delay. Queries and ingestion
are also limited to the last 24 hours. Physical deletion is asynchronous.
The local-path requests do not enforce filesystem quotas. Monitor actual free
space. Maintenance refuses a store above its 1 GiB snapshot budget. Preserve
required data and resolve capacity before retrying.

## Respond to alerts

Prometheus evaluates rules every 15 seconds. The **Pending and firing alerts**
panel displays their state. The profile has no external notification receiver.

| Alert | Condition | Operator response |
| --- | --- | --- |
| `RepeatedDeploymentFailures` | Estimated increase of at least two failed create, update, reapply or rollback operations in 15 minutes, sustained for 30 seconds | Review operation history, image availability and readiness. Verify that recovery restored the previous revision. |
| `SustainedResourcePressure` | Available memory below 10% or available storage below 15% for five minutes | Check the node and volume usage. Reduce load or add capacity. Preserve retained data before cleanup. |
| `PlatformScrapeDown` | Failed scrape for two minutes | Check broker readiness, DNS, policy and the original credential resources. A stopped Prometheus instance cannot evaluate its own outage. |

The [rule replay](../tests/e2e/fixtures/monitoring/alerts.yml) checks firing
and recovery with synthetic series in the installed Prometheus binary. It
requires no disk-filling or memory-exhaustion experiment on a live server.

## Remove or recover the profile

**Removal erases both monitoring stores and the generated credentials.**
It leaves platform and application namespaces in place. If the history is
needed, complete and verify an [encrypted backup](../docs/user/backup-restore.md)
before removal. Run the following on the server and enter the installation ID
reported by the first command.

```bash
sudo platform-maintenance monitoring status
read -r -p 'Installation ID to confirm removal: ' INSTALLATION_ID
sudo platform-maintenance monitoring disable --confirm-installation "$INSTALLATION_ID"
sudo platform-maintenance monitoring status
```

The expected final state is `disabled`. The maintenance lock excludes active
backup, restore and upgrade operations. A partial create records `creating`
in private host state. Inspect the error, use the same guarded removal command,
then try enabling again. For an interrupted removal in `removing`, repeat
the removal command with the original ID. An unrecorded create response,
replacement UID, drift or foreign object blocks automatic removal. Preserve
the receipts and investigate the exact resources before retrying. Do not
delete the namespace manually or reconstruct ownership from labels.

The [maintenance contract](README.md#monitoring-maintenance) describes writer
ordering, encrypted recovery and the on-disk verification boundary.
