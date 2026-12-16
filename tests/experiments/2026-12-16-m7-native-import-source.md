# Native recovery-image import correction — source verification

Date: 2026-12-16. Tested source: `c87de751cc2a8a2121e24af337403ea6a973b0c3`.
[PR #48](https://github.com/piotrek1459/k8s-internal-platform/pull/48),
[tracker #44](https://github.com/piotrek1459/k8s-internal-platform/issues/44),
[machine-readable results](2026-12-16-m7-native-import-source.json).
Subsequent documentation/evidence changes retain the tested implementation trees.

## Result

The correction passes **212 Python regressions**, shell syntax checks, all five
PR checks, two targeted local ARM64 cases and the full hosted AMD64 E2E suite:
**41 cases, zero failures/errors/skips**, 48 recorded messages.

[Full E2E run 49766229409](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/49766229409)
tested the exact source above from 09:39:36 to 10:38:32 UTC. Its downloaded
50,010-byte artifact `16988671335` matches authenticated SHA-256
`f3acf2508e99d783750ce146f30607dfefc4679c72f0717edfcc871958c80a46`.
The retained [JUnit](2026-12-16-m7-native-import-source/junit.xml),
[controlled step messages](2026-12-16-m7-native-import-source/step-messages.json.gz),
[local targeted JUnit](2026-12-16-m7-native-import-source/local-targeted-junit.xml),
[Linux sandbox](2026-12-16-m7-native-import-source/upgrade-sandbox.json) and
[actual systemd supervision](2026-12-16-m7-native-import-source/systemd-supervision.json)
are hashed in the manifest. Arbitrary command logs, credentials, cookies and
kubeconfigs are excluded. The bundle case's `0.1.2` version is the development
fallback, not a publication.

## Correction and regression

The [published v0.2.4 native attempt](2026-12-16-v0.2.4-native.md) fails before
writer shutdown because containerd's default matcher accepts an omitted ARM32
compatibility manifest. Both pre-stop verification and later recovery now call
the same production consumer with explicit `linux/<source architecture>`.
Original repository names and root index digests remain intact; extra foreign
architecture layers are unnecessary.

The extended held-upgrade case publishes a synthetic native/compatibility index
into the owned registry. The producer exports only native content, retaining the
exact index. The test proves the foreign manifest is absent, reproduces the
original default-import error, imports through `UpgradeHost.import_workloads`
and starts a Kubernetes Pod with `imagePullPolicy: Never`. It passes on local
ARM64 and hosted AMD64. This combines producer and actual consumer behavior;
the earlier separate producer test and single-platform consumer archive did not
cover this failure.

The fixture preserves the original repository, matching recovery. An initial
cross-repository alias produced `ErrImageNeverPull` despite successful CRI image
inspection. A controlled same-repository probe started successfully. This is
consistent with the pinned [kubelet image manager](https://github.com/kubernetes/kubernetes/blob/v1.36.5/pkg/kubelet/images/image_manager.go),
which checks image credential access as well as local presence. No credential
policy was disabled to make the test pass.

Existing held Helm replacement, broker SIGKILL, session/resource preservation,
write refusal, eleven-scenario Linux age/SQLite/file/SIGKILL recovery, actual
systemd descendant cleanup and fresh bundle workflows remain green. Application
execution inputs, migrations and Go dependencies are unchanged.

## Remaining acceptance

The native Pi remains healthy on unmodified v0.2.1 platform/source helpers.
The published v0.2.4 coordinator's supported cancellation/cleanup succeeded;
original CA/session, business rows, uploaded bytes, claims and all seven Ready
Pod identities were preserved. Three additional published read-only rejection
checks pass with unchanged configuration and no maintenance entry.

The correction has not been published or installed on the Pi. Administrator
merge/manual release precedes asset verification and native preparation,
independently verified encrypted copying, successful upgrade, injected target
failure with actual state restoration and interruption/reboot acceptance.
M7-AC02–05 remain open. M5 physical restore and M6 B/C remain separately deferred;
B machine credentials/schema-transition support and C private CI/native AMD64
remain later M7 increments.
