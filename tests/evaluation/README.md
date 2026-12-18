# Reference-host evaluation

These opt-in experiments complement the [verification suites](../README.md).
The M8 host sampler reads an existing native installation. The M4 lifecycle
experiments below create temporary owned applications. The evidence-handling
regressions run on every PR.

## Lightweight host baseline

Use the published installation on the Pi and the matching repository checkout.
Record the board, storage medium, OS, profile, application versions, replica
counts, resource limits and any other traffic. Keep the system unchanged
during each window. Confirm that the optional monitoring stack is absent.
The sampler reads local Linux counters, the installed release manifest and
Pod inventory through the installer-owned `kubectl`. It performs no cluster
writes and needs no administrator cookie. Run from the repository root on
the selected native host with Python 3.10 or later.

```bash
umask 077
attempt=$(mktemp -d)
printf 'Evidence directory %s\n' "$attempt"
for trial in 1 2 3; do
  sudo python3 -B tests/evaluation/observability.py --condition idle \
    --seconds 30 --output "$attempt/idle-$trial.jsonl" || break
  sudo tail -n 1 "$attempt/idle-$trial.jsonl"
done
```

Each new file is private and created exclusively. Omit `--output` to stream
the same JSON Lines over an existing private connection. Keep failed attempts.
A successful 30-second window has 31 counter readings, equal before/after
inventory, a final `complete: true` record and exit status zero. An interrupted
stream without the summary is incomplete. A reset, missing counter, unready Pod or changed container invalidates the run.
A timing error over half a second also invalidates it. This includes both a
missed sample deadline and a change in the offset between wall and monotonic
time.
A failure record names the stage without including raw command output.

- CPU busy percentage uses deltas of the first eight aggregate `/proc/stat`
  counters. Idle and I/O wait are excluded from busy time. Guest fields
  would double-count CPU. A decreasing counter invalidates the interval.
- Used memory is `MemTotal − MemAvailable` from `/proc/meminfo`. The summary
  reports the median. See the [Linux proc documentation](https://docs.kernel.org/filesystems/proc.html).
- Disk figures cover the entire filesystem containing `/var/lib/rancher/k3s`.
  Report minimum available bytes and the signed change in used bytes. A
  background write can change the result independently of the platform.
- The workload fingerprint covers application image IDs, resource settings
  and replica multiplicity. A separate fingerprint includes Pod and container
  identities and restart counts. Record the workload configuration separately.
  The fingerprints alone cannot establish equal traffic or application data.

For a loaded run, prepare a disposable HTTPS demo showing `v1` on `/version`.
Use a separate workstation with the verified public CA. Set `APP_URL` to the
demo origin and `CA_FILE` to the certificate path. Start an 85-second recording
on the Pi with `--condition loaded --seconds 85`, then launch the client on
the workstation within five seconds of the first sample.

```bash
python3 -B tests/evaluation/load.py --url "${APP_URL%/}/version" --ca "$CA_FILE" \
  --version v1 --rate 20 --warmup 10 --seconds 60 --output ./loaded-client-1
```

The condition is declared by the operator. The sampler generates no traffic.
Synchronize both clocks, retain the client requests, verify the expected
1,200 steady requests and compare only samples overlapping the steady phase.
The host summary covers the entire 85 seconds including the margins. Repeat
three times with separate files. For M8 D, alternate which profile runs first,
hold release, hardware, workload and cache state constant, and report paired
differences with the range, client errors, throughput and latency. Reject an
unmatched pair and retain both attempts. A short idle run alone cannot quantify
monitoring overhead or sustained storage growth.

## Paired monitoring comparison

The [v0.2.11 reference run](../experiments/2026-12-18-v0.2.11-native.md)
can be recomputed offline from the repository root with Python 3.10 or later.
Neither SSH nor an active cluster is needed to read the retained data.

```bash
python3 -B tests/evaluation/compare_monitoring.py \
  tests/experiments/2026-12-18-v0.2.11-native/paired
```

### Repeat on a dedicated test host

**Switching off the profile deletes monitoring history and credentials.**
Use a disposable installation or obtain approval and preserve required history
first. Keep the two original applications running. Follow the
[profile guide](../../observability/private-profile.md) for controlled
transitions. No evaluation script installs or removes software.

1. Use the same release, node and checkout on both sides. Prepare the
   [LAN demo](../manual/m8-monitoring.md#2-deploy-and-update-one-app) at v1
   and leave its one replica unchanged. Check `/version` over verified HTTPS.
   Warm all four product images before measuring. Retain the workload resource
   settings, network path, host configuration and any unrelated traffic.
2. Collect three complete pairs. Start with **full → lightweight**, then
   **lightweight → full**, then **full → lightweight**. The reverse alternating
   order is also valid. Before each transition check ownership, free space and
   the original applications. After each switch check readiness, claims and
   application responses. For full mode verify a healthy scrape and both data
   sources. Allow at least 30 seconds after each transition. Keep the
   installation unchanged during sampling.
3. For each of the six trials create a **new** folder, for example
   `pair-1/full`. Store `clock.json`, `idle.jsonl`, `loaded.jsonl` and
   `client/{started.json,requests.jsonl,summary.json}` together. Use a private
   directory outside the checkout for the initial collection.

On the workstation, set `PI_SSH` to an existing trusted SSH login with
non-interactive authentication or a private multiplexed connection. Set
`TRIAL` to the new trial directory. Immediately before idle sampling,
retain the shortest of three clock checks.

```bash
umask 077
mkdir -p "$(dirname "$TRIAL")"
mkdir "$TRIAL"
python3 -B - "$PI_SSH" "$TRIAL" <<'PY'
import json, pathlib, subprocess, sys, time
samples = []
for _ in range(3):
    sent = time.time()
    host = subprocess.check_output(
        ['ssh', '-o', 'BatchMode=yes', sys.argv[1], 'date +%s.%N'], timeout=10)
    received = time.time()
    samples.append((received - sent, sent, received, float(host)))
rtt, sent, received, host = min(samples)
if rtt > 0.5 or abs(host - (sent + received) / 2) > 0.5:
    raise SystemExit('Check workstation and Pi clock synchronization')
with (pathlib.Path(sys.argv[2]) / 'clock.json').open('x') as out:
    json.dump(dict(sentEpochSeconds=sent, receivedEpochSeconds=received, hostEpochSeconds=host), out)
PY
```

On the Pi, use the matching `PROFILE` (`full` or `lightweight`) and a fresh
private directory. The explicit profile requires the installer receipt and
the corresponding live Pod inventory. The older baseline command without
`--profile` cannot serve as one half of a pair.

```bash
umask 077
capture=$(mktemp -d)
printf 'Pi capture directory %s\n' "$capture"
sudo python3 -B tests/evaluation/observability.py --profile "$PROFILE" \
  --condition idle --seconds 30 > "$capture/idle.jsonl"
set -o pipefail
sudo python3 -B tests/evaluation/observability.py --profile "$PROFILE" \
  --condition loaded --seconds 85 | tee "$capture/loaded.jsonl"
```

Keep the following workstation command ready. Start it within five seconds
of the first `sample` line of the **loaded** window. Supply the verified CA,
the demo origin and the Pi address. The address override preserves certificate
and hostname verification. A fresh client directory is required.

```bash
python3 -B tests/evaluation/load.py --url "${APP_URL%/}/version" \
  --ca "$CA_FILE" --address "$PI_ADDRESS" --version v1 --rate 20 \
  --warmup 10 --seconds 60 --redact-target --output "$TRIAL/client"
```

After sampling, copy `idle.jsonl` and `loaded.jsonl` from the printed Pi
directory to `$TRIAL` over the same private SSH connection. Streaming the
sampler output directly over SSH is also supported. Preserve failed attempts
separately. Never splice requests or host readings between attempts.
The analyzer accepts either plain JSON Lines or the same bytes compressed
as `.jsonl.gz`. Exactly one form per trace is allowed.

Each trial must contain 31 idle and 86 loaded readings and all 1,400 scheduled
requests. The first 200 are warmup. The analyzer uses the SSH midpoint to
match host timestamps to the next 60 seconds, recomputes summaries and checks
for gaps, restarts, inventory changes, saturation and order. The results
include successful responses per second, errors and nearest-rank p95 for
successful responses. Failed requests remain in the denominator. Without
a successful steady response there is no latency comparison.

Report full minus lightweight for each pair, then the median and range of
the three differences. CPU differences are percentage points. Disk deltas
use the signed filesystem change within each window. They cannot establish
a daily growth rate or isolate the stores from other writers. Stable
fingerprints support comparisons across files. Inspect the complete output
before sharing it because hashes can still link records.

Restore the agreed final profile, remove only the disposable app, and
verify the two original apps, their data and the final monitoring state.

## Core lifecycle experiments

The fixed [protocol](../../docs/evaluation.md) and [plan](plan.json) define
the M4 experiment. Python 3.10+, cgroup v2 with `memory.peak`, the installer-owned tools and root
access to the reference Pi are required. The separate HTTPS load client uses only
Python's standard library. No monitoring stack, Docker dependency, synthetic
operator-time estimate or global container-store prune is introduced.

## Preparation

Retain each attempt in a new private output directory. Prepare a private JSON
file containing the existing administrator `password` field (mode 0600), the
public issuing CA certificate and the published `release.json`. Do not pass a
password in an argument or place any credential in Git. Generated cookies remain
in memory and are revoked when the client closes. The SSH password and private
CA key are not experiment inputs.

Copy the exact `broker/internal/helm/chart` directory from the release manifest's
Git commit. This is the chart embedded in the broker. The documented
`deploy/helm/application` directory also includes examples/README files; those
change Helm's stored chart identity despite matching templates. The runner
compares the complete stored chart and manual configuration with the API's
actual execution. Copy the tooling and fixed plan to the Pi; record their source
commit/file hashes before executing. Authenticate and inspect background workloads
before timing.

The committed `plan.json` preserves the original v0.1.10 calibration candidate.
For a new release, prepare a separate plan before collection with its exact
`referenceRelease` and intended resource profile; retain and hash that copy with
the results. The accepted v0.1.11 copy is
[`resource-plan.json`](../experiments/2026-11-27-v0.1.11-native/resource-plan.json).
Historical plans/results must not be rewritten to make them match a newer release.

In a privileged Pi shell, from the copied evaluation directory:

```bash
umask 077
evaluation_args=(
  --plan plan.json --release-manifest release.json
  --state access.json --ca ca.crt
  --management-url https://platform.home.arpa:8443 --address 192.168.68.227
  --chart embedded-chart
)
python3 tools/run.py healthy "${evaluation_args[@]}" --output smoke-01
python3 tools/run.py lifecycle "${evaluation_args[@]}" --output lifecycle-01
```

The first command checks healthy scenarios; the second includes the six real
300-second unhealthy-update waits and therefore takes more than 30 minutes.
Three repetitions alternate method order. Preparation/authentication precede
measurement; actual HTTP through the Service proxy completes both methods.
Manual failure handling explicitly invokes scripted Helm rollback, so it measures
system execution rather than a person's response time. Missing/failed scenarios
or failed timing targets produce a failing summary/exit code.

Successful runs delete their own applications/releases and retain platform
history. An interrupted run retains `owned.json`. After inspecting its current
operations, use the guarded cleanup command; it refuses changed identities,
active operations, foreign names and recreated Helm Secrets:

```bash
python3 tools/cleanup.py --run lifecycle-01 \
  --state access.json --ca ca.crt \
  --management-url https://platform.home.arpa:8443 --address 192.168.68.227
```

## Resource and request observations

Create one fixture at a time, using a new directory for every repetition:

```bash
python3 tools/run.py load-fixture "${evaluation_args[@]}" --output go-01
# Add --public-image for the plan's pinned unprivileged Nginx workload.
# load-fixture.json contains the owned app ID and HTTPS URL; no credentials.
python3 tools/host.py --app-id APP_ID --output go-01/host --seconds 110
```

Once `host/ready.json` exists, preserve the initial 30 seconds as idle. At that
boundary, run the following from a separate workstation for 10 seconds of warmup
and 60 seconds of loaded observations. Retain clock offset and actual start/end
timestamps. Use `/version` and `--version v1` for the demo, or `/` and
`--contains 'Welcome to nginx!'` for Nginx:

```bash
python3 tests/evaluation/load.py \
  --url https://OWNED_HOST.apps.home.arpa:8443/version \
  --ca /private/path/ca.crt --address 192.168.68.227 \
  --version v1 --rate 20 --warmup 10 --seconds 60 --output .local/load/go-01
```

The explicit IP override preserves SNI and normal CA/hostname validation. The
client uses HTTP/1.1, up to 32 workers and a bounded outstanding-request count; the initial four-slot client was retained
as an invalid attempt after unsent requests during a latency burst. The amended
plan repeats the entire resource matrix with the original rate/targets;
client saturation, late scheduling, missing responses and unexpected content
remain failures. This controlled client does not measure browser usability or
all browser protocols. After sampling, delete the fixture with `cleanup.py`.
The client flushes raw observations as they complete; interruption leaves a partial
trace without a passing summary. Existing traces/sampling directories are refused.

Repeat three times for each workload, alternating workload order. Avoid unrelated
load during this matrix. Retain raw JSONL alongside summaries.

Use `analyze.py --host go-01/host --client .local/load/go-01 --plan plan.json
--fixture go-01/load-fixture.json --output result.json` on a machine with both datasets. The analyzer requires a
complete load interval, stable container identity, sufficient samples and matching
counts; it records throttling, peaks and target failures rather than treating
missing counters as zero.

## Public image cache conditions

Only after the sampled Nginx fixture is deleted, the optional command below may
remove the exact unused predeclared CRI image reference. Live Pod identities and
every retained revision of undeleted applications are checked first. It never
removes shared content directly or prunes the store:

```bash
python3 tools/pulls.py "${evaluation_args[@]}" --output pulls-01 \
  --allow-remove-unused-reference
```

Three pull-required/cached pairs retain native manifest/config/layer inventories,
missing compressed layer bytes, unpacked native snapshot-chain identities, Kubernetes pull events and actual image identity.
The actual runtime snapshotter is verified; both compressed content and unpacked
native layer-chain snapshots must be absent before a fully cold pull is claimed.
A missing image reference with all layers present is **not** a fully cold pull;
fully cold, partial-cache and all-content-cached results remain separate. A reset
refusal is evidence and must not be bypassed by broad pruning.

## Manual functional acceptance

The [manual E2E walkthrough](../manual/README.md) replaces the timed human
comparison as of 2026-12-03. It covers installation, normal Mac browser/LAN setup,
public UI images, bundled API images, lifecycle/recovery, reinstall/reboot and
cleanup. Record real functional outcomes in its Markdown checklist. No comparison
CSV or human timing parser is required.

The original benchmark plan and curated results remain unchanged; their pending
human fields describe the scope at collection. Automated backend timings remain
system measurements and do not establish human operator time or usability.

Curated raw JSONL may be retained as deterministic `.jsonl.gz` files. The analyzer
reads those when the corresponding plaintext file is absent and hashes the expanded
bytes, allowing the committed dataset to be recomputed without a cluster.
