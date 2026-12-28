# Implementation status and next work

Updated: 2026-12-18. This document distinguishes implemented behavior, executed
verification and remaining scope. Plans and passing unit tests are not evidence
of acceptance on every deployment target.

The original **M0–M4 core baseline is complete** through published v0.1.12 and
its retained source/native evidence. Current work adds features and improves user
experience; its own acceptance does not reopen the completed baseline.

## Current implementation

The platform and its applications run in one single-node K3s cluster. A Go
process serves the static Svelte UI and JSON API, stores metadata in SQLite,
executes a durable serial operation queue and manages applications through its
embedded first-party Helm chart.

| Area | Implemented behavior | Acceptance boundary |
| --- | --- | --- |
| Distribution | Manually dispatched releases pin a selected branch HEAD, run regression/E2E gates and publish ARM64/AMD64 OCI bundles, installer, guide and checksums. Normal publication is the default. | [v0.2.11](../tests/experiments/2026-12-18-v0.2.11-native.md) passed artifact verification, 46 release cases, a fresh ARM64 bundle test on k3d and a reference Pi upgrade from v0.2.10. Native AMD64 installation (AC06) is [deferred](../tests/manual/final-validation.md). |
| Installation | Published v0.1.15 passed both first fresh home profiles, browser setup, same-version retention and reboot on the reference Pi. The installer provisions pinned K3s/Helm, native OCI digests and CNI ownership. | Prior failed attempts remain retained. Only verified owned test state was archived/reset. Cross-version replacement requires the explicit transaction. Restoration of those earlier archives remains unverified. |
| Upgrade compatibility | A1 release state/execution fingerprints, privately retained release metadata and offline read-only host assessment are accepted through [v0.2.3 publication/native validation](../tests/experiments/2026-12-15-v0.2.3-upgrade-assessment.md). Both native bundles, 39 strict release E2E cases and five reference-Pi assessment/guard cases pass. | The published checker corrects v0.2.2's managed `0750` home-state rejection without changing the installed v0.2.1 platform, CA or business data. The [native v0.2.5 transaction](https://github.com/piotrek1459/k8s-internal-platform/issues/44#issuecomment-7786954918) passed preservation and pre-commit recovery. Post-commit resumption passed on v0.2.7. |
| Authentication | Single-administrator setup, expiring bootstrap token, Argon2id password hashing, hashed sessions, logout and mutation-header checks. Root navigation selects setup on a fresh installation. | Published v0.1.8–v0.1.12 LAN browser/cookie acceptance passed; login throttling/password recovery remain outstanding. |
| Machine tokens | Since v0.2.6, [private automation](user/machine-tokens.md) can read one app's version and operation progress or submit an image digest for the same repository. Hashed credentials expire, can be revoked independently and identify the actor in history. | Home HTTP disables issuance and bearer use. The v0.2.7 migration and scoped deployment passed on the Pi. The [private CI tools](../examples/private-ci/README.md) deployed to the Pi from a workstation. GitHub Actions with GHCR and a dedicated private runner remains deferred (AC08). |
| UI/API | CamelCase workload status, nested error messages, object-shaped Secret versions, Secret-reference submission, lifecycle/history screens and recovery retry. | Released diagnostics include bounded application logs/events and drift inspection; the complete configuration editor remains planned. Home profiles preselect LAN exposure and allocate app names; the local development profile uses Internal exposure. |
| Application lifecycle | Digest-pinned deployment, update, scale 2/0/1, restart, reapply, rollback and deletion with retained history. | Replicas on one node do not provide host availability. Published v0.1.16–v0.1.17 add application volumes; coordinated recovery has separate C acceptance. |
| Resource profile and draining | Published v0.1.12 application chart 0.1.3 and broker defaults use measured 25m/48Mi requests and 250m/128Mi limits. A native five-second preStop sleep allows routing propagation before shutdown; lifecycle drift is reported. | Six joined Pi load trials passed 7,200 steady requests; cold/cached pulls and native explicit-profile checks are retained. Direct-Helm source comparison reduced observed rollout failures from 31/375 to 0/375 across three updates. Published embedded-chart/default checks passed on native Go/Nginx. The Service-routing correction passed [published v0.1.12](../tests/experiments/2026-11-27-v0.1.12-native.md) with 2,400/2,400 rollout/broker-outage app requests. The old v0.1.11 failure remains retained. |
| Temporary files | A Pod-local `/tmp` emptyDir, introduced in chart `0.1.1` and retained through source chart `0.1.5`, provides temporary storage with a 64Mi size limit and non-root filesystem-group access. | Published `v0.1.3` passed unpatched browser deployment of unprivileged Nginx and real HTTP verification on the Pi. The volume is ephemeral; it does not provide M5 persistence. |
| Execution snapshots | Image digest, exact Secret references, chart version, embedded chart content digest, canonical values hash and stable restart token are recorded before apply. | A different chart artifact is refused; old chart retrieval and rollback across chart changes are not implemented. See the M7 boundary and core acceptance tracker. |
| Recovery | Interrupted success requires target release identity, matching chart/values and healthy matching live resources. Current source clears failed-candidate fields, restores the prior route/absence and retries restoration without executing a failed candidate again. | Four external crash barriers and the restoration/disclosure matrix have disposable-cluster coverage. Published v0.1.10 passed native failed restoration/verification, guarded retry and disclosure checks; its six broker replacements retained the original session/PVC. Ambiguous/pending state remains blocked. |
| Configuration Secrets | From v0.1.6: immutable versions, exact references, durable deletion reservations, UID/ownership-guarded physical removal and retry. Published v0.1.7 verified browser creation/versioning, reference refusal, deleted-history cleanup and partial retry across actual broker replacement on the Pi. | Controlled negative-path disclosure passed published v0.1.10; historical orphan collection remains separate. Original v0.1.7 session/PVC/history survived the native retry and reinstall/reboot checks. |
| Registry credentials | Immutable Kubernetes Docker configuration Secrets support inspection and kubelet pulls. SQLite contains metadata only. Credentials are registry-scoped and deletion is guarded by active/rollback references. | Password creation does not itself verify registry access. Credential rotation and external registry-provider variations require separate acceptance. |
| Diagnostics | Published v0.1.7 verified bounded owned logs/events, managed-Secret masking, escaped text and field-only drift on the Pi. Current source covers controlled disclosure failures including failed Helm storage writes. | Current-resource reads are not a durable archive. Audit browsing and capacity reporting remain open. Controlled disclosure paths passed published native v0.1.10 acceptance. |
| Observability | The lightweight profile provides [private broker metrics](../observability/README.md). The [optional profile](../observability/private-profile.md) adds private Prometheus, Grafana, Loki and Alloy. | [M8 A](../tests/experiments/2026-12-17-v0.2.9-native.md) passed AC01–03. [M8 B](../tests/experiments/2026-12-17-v0.2.10-native.md) passed AC04 on v0.2.10. [v0.2.11 Pi evidence](../tests/experiments/2026-12-18-v0.2.11-native.md) covers the dashboard, live deployment failure and recovery, synthetic pressure and paired overhead. [Operator acceptance](../tests/experiments/2026-12-18-v0.2.11-native.md#operator-acceptance) completed M8 on 2026-12-18. |
| Networking | Default SSH/ClusterIP access; published v0.1.8 private LAN HTTPS binds an explicit IPv4 address, enforces actual-source CIDRs and uses an existing TLS Secret. | Separate-workstation hosts/CA trust, normal browser/UI/API HTTPS, cookies, forged-header/listener isolation and reinstall/reboot retention passed. Router wildcard-DNS automation and M6 public routing are separate. Built-in Traefik/ServiceLB remain disabled. |
| Public gateway foundation | Optional separate controller/class/ClusterIP Service, read-only RBAC and separate TLS; default absence and coordinated-maintenance support. Public app creation remains unsupported. | M6 A [source verification](../tests/experiments/2026-12-13-m6-a-source.md): 39 E2E cases and five fast checks pass. Published v0.2.1 [assets and 39-case release E2E](../tests/experiments/2026-12-14-v0.2.1-publication.md) pass verification. [Native A validation](../tests/experiments/2026-12-14-v0.2.1-native.md) passed fresh installation, retention, normal browser, isolation, enabled-gateway backup and actual reboot. The gateway is disabled again; B publication and C internet/external acceptance remain pending. App-namespace Secret read scope is explicit; management Secret reads are denied. |
| Home onboarding | Installer profiles, protected expiring setup, generated local app URLs, device enrollment and independent network policies. Published v0.1.15 reserves CNI interfaces before K3s startup. | First-attempt published HTTP/HTTPS installation, normal Mac browser workflows, same-version/K3s restart and actual reboot retention passed. The administrator accepted the remaining manual checklist on 2026-12-08. The acceptance record identifies this as reported evidence; migration/upgrades remain refused. |
| Persistence | A platform PVC retains SQLite, accounts, sessions, revisions and history. Increment A adds per-app SQLite/upload storage; published v0.1.17 adds volume list/history, exclusive reuse and confirmed durable deletion. | A is published in v0.1.16; published release CI/assets, automated Pi validation and administrator-reported manual acceptance passed. B passed release E2E (36 cases, zero failures/errors/skips) and [automated Pi validation](../tests/experiments/2026-12-11-v0.1.17-native.md). Administrator B manual acceptance was reported on 2026-12-12. The v0.1.18 native backup failure is corrected in published v0.1.19, which passed [native backup, interruption/reboot/resume and independently verified Mac copying](../tests/experiments/2026-12-13-v0.1.19-native.md). AC09 has native evidence; physical replacement-storage restore and final manual acceptance remain open in [issue #31](https://github.com/piotrek1459/k8s-internal-platform/issues/31). |

## Known correctness and integration gaps

M7 A1 is accepted. A2 source implements the explicit upgrade and state-restoring
recovery transaction. Its [source verification](../tests/experiments/2026-12-15-m7-a2-source.md)
passes 212 Python regressions, all five PR checks, 41 E2E cases with zero
failures/errors/skips and actual systemd supervision. AC01–05 and AC07
are accepted for the reference installation. Compatibility assessment alone
never authorizes replacement.

Published v0.2.4 passes seven-asset verification, both native bundles and 41
release E2E cases with zero failures/errors/skips. Its
[first native preparation](../tests/experiments/2026-12-16-v0.2.4-native.md)
fails before writer shutdown or target replacement: the default containerd
matcher requests an omitted ARM32 compatibility manifest from the ARM64 recovery
archive. Supported resume/cancellation retains the original CA, session, business
rows/uploads and all seven Ready Pod identities. A diagnostic explicit ARM64
import passes; it does not establish a native upgrade or state restoration.
The [correction's source verification](../tests/experiments/2026-12-16-m7-native-import-source.md)
passes 212 Python regressions, five PR checks and 41 E2E cases without failures,
errors or skips, including production import/Pod startup on local ARM64 and
hosted AMD64. [v0.2.5 publication](../tests/experiments/2026-12-16-v0.2.5-publication.md)
verified all seven assets, both six-image bundles and 41 release E2E cases with
no failures, errors or skips. The [native rehearsal](https://github.com/piotrek1459/k8s-internal-platform/issues/44#issuecomment-7786954918)
verified recovery to v0.2.1 after coordinator loss and reboot, then upgrade to
v0.2.5 with a separately verified encrypted copy and a second reboot.

[M7 B source verification](../tests/experiments/2026-12-16-m7-b-source.md) covers
browser issuance, a real K3s digest update, cross-app denial and revocation
across a broker restart. All 42 hosted E2E cases passed without failures,
errors or skips. The Linux sandbox applies the seventh migration to a cold
SQLite fixture and restores the original database on injected failure.
A separate disposable ARM64 K3s cluster migrated a database created by the
published v0.2.5 broker. The same session, claim and revision survived. The
source-built target refused token issuance while fenced and deployed v2 after
writes reopened. [v0.2.6 publication and native checks](../tests/experiments/2026-12-17-v0.2.6-native.md)
verified seven assets and 42 passing release E2E cases. The read-only Pi check
passed. Preparation tried to fetch two older local demo images from a registry.
Cancellation preserved v0.2.5. The corrected source exported both cached digests
on the Pi. The [v0.2.7 retry](../tests/experiments/2026-12-17-v0.2.7-native.md)
passed all 42 release E2E cases and completed the migration. Following
coordinator loss during traffic resumption, a new scale operation succeeded.
Resume preserved both replicas and the deployment generation. Trusted HTTPS,
the session, original apps, database, upload and volume identities survived.
Scoped deployment, denial and revocation passed on the upgraded host.

The [M7 C source checks](../tests/experiments/2026-12-17-m7-c-source.md)
exercise a real registry push, scoped admission, polling and the live revision
on disposable K3s. The [v0.2.8 release and Pi rehearsal](../tests/experiments/2026-12-17-v0.2.8-validation.md)
verified seven assets and all 43 E2E cases. The private workstation published
an ARM64 image. The Pi served the exact commit after deployment and refused
the revoked token. No platform upgrade was performed. The [final validation checklist](../tests/manual/final-validation.md)
tracks the clean AMD64 host and the separate private GitHub Actions workflow.

Two preceding failures remain historical evidence: the first v0.2.3 release
attempt stopped at Docker Hub registry bootstrap before any E2E case, and the
v0.2.2 native checker rejected managed home permissions. The
[bootstrap record](../tests/experiments/2026-12-15-registry-bootstrap.md) and
[v0.2.2 native record](../tests/experiments/2026-12-14-v0.2.2-upgrade-assessment.md)
retain those observations. The subsequent manual v0.2.3 publication succeeds with
the pinned official ECR registry; its [publication/native report](../tests/experiments/2026-12-15-v0.2.3-upgrade-assessment.md)
records six verified assets, 39 release E2E cases with zero failures/errors/skips,
45 step messages and the passing published checker. Other dependencies retain
their existing registry sources.

Published [v0.1.18](../tests/experiments/2026-12-12-v0.1.18-publication.md) passed
38-case release E2E, first fresh home-HTTPS Pi installation and normal trusted
Mac browser access. Its [native backup](../tests/experiments/2026-12-12-v0.1.18-native.md)
refused before maintenance on Kine's live socket; a separate read-only check
also reproduced refusal of normal setgid PVC directories. The focused source
correction omits only the owned runtime socket and preserves safe directory
inheritance bits; 154 Python regressions and the expanded Linux sandbox passed.
A source-only read-only check accepted the actual Pi layout without patching
installed helpers. The [corrective source report](../tests/experiments/2026-12-12-native-backup-fix-source.md)
records all 38 full E2E cases passing with zero failures, errors or skips at
`17babd80965fea084c8cdf2f7a2840c630971480`; artifact `16637985101` matched SHA-256
`2a5fed50a50324bcd837aa9bbd8fac4b04e46e1cb1db3bc7c7aa6c32649c0278`.
Published [v0.1.19](../tests/experiments/2026-12-13-v0.1.19-publication.md)
includes that correction and passed 38 release E2E cases without failures,
errors or skips. Its [native validation](../tests/experiments/2026-12-13-v0.1.19-native.md)
passed fresh installation, trusted browser access, encrypted backup, independently
verified Mac copy and published payload verification. Actual SIGKILL during copying,
reboot with both enabled startup conditions refusing, and supported resume
retained original sessions, volumes, data and Secrets. The earlier unobserved SSH
command exit is retained separately from the later supervised exit-zero backup.
AC09 has native evidence. Physical restore and final acceptance remain pending;
AC10–12 and M5 stay open. Full M7 remains partial.

On 2026-12-13, the administrator deferred the physical replacement-storage
rehearsal to final project validation. It is recorded as **deferred / not run**.
Subsequent planning and implementation may proceed while this acceptance gate
remains open. Automated E2E requirements and executed results are unchanged.

The [LAN-first implementation](home-network.md) adds home profiles, protected
setup, automatic names/certificates, independent source policies and browser
settings. The [v0.1.15 native record](../tests/experiments/2026-12-07-v0.1.15-home-native.md)
accepts first-attempt fresh published installation for both profiles. Each started
without CNI configuration, preflight left it absent and the installer created the
owned NetworkManager exclusion itself. Normal Mac browser lifecycle/isolation,
gateway policy confirmation, original-session retention through same-version
reinstall/K3s restart and actual reboot passed. CNI ownership persisted after boot.

The failed first v0.1.14 installation and later conditional operator fault
injections remain in their historical report. Its direct NetworkManager/CNI cause
is corrected in published v0.1.15. Those previous fault injections were not
repeated or counted as new release executions; broker/UI/API/chart/demo source is
unchanged between these releases.

The [administrator acceptance](../tests/experiments/2026-12-08-home-onboarding-acceptance.md) on 2026-12-08 completes the remaining
manual checklist and final review for issue #16. The overall confirmation is
recorded as administrator-reported evidence, including the independent-client/
access-policy gate; no per-step device details or new raw traces were supplied.
The issue is complete for the recorded scope. The [operator runbook](../tests/manual/native-acceptance.md)
and historical [v0.1.12 procedure](../tests/manual/operator-v0.1.12.md) remain
references. M0–M4 and the additional LAN follow-up are complete; full M7 is partial.

The previous status/restart acceptance skips have been removed. E2E acceptance
requires a non-empty suite with zero failures, zero skips and no expected-failure
waivers; its summary records the tested source commit. Recovery no
longer accepts an arbitrary deployed Helm release as proof that a target was
applied. Ambiguous state deliberately retains `needs_attention` and the mutation
lock; a new rollback cannot bypass that lock. After addressing the underlying
cause, `POST /apps/{id}/recover` or **Retry recovery** requeues the existing
blocked operation under the application-version guard.

Published `v0.1.3` resolves the Nginx temporary-files gap observed in `v0.1.2`.
The unmodified release passed the native browser workflow, same-version rerun and
host reboot. The [new report](../tests/experiments/2026-11-23-core-acceptance.md)
records those results and the direct Helm baseline on the reference Pi.

Explicit deletion provides a resolution for a blocked first create with no
successful predecessor. It preserves the failed candidate and atomically
transfers its lock to tracked cleanup. Running work and unresolved updates remain
protected. Cross-version platform upgrades, unavailable historical chart artifacts,
pending Helm transactions and failed restoration retain their stated boundaries.
Published v0.1.7 passed native diagnostics/drift and the Secret cleanup correction
introduced in v0.1.6. Browser/API reference refusal, actual value/metadata removal
after dependent-app deletion, partial refusal/reservation across broker replacement
and guarded browser retry all passed. The original v0.1.7 administrator/session/
app/revision/history/PVC identity and HTTP survived reinstall/reboot. The
[native report](../tests/experiments/2026-11-23-v0.1.7-native.md) records source/image
identity and evidence. The preceding v0.1.5 failure remains in its
[dated report](../tests/experiments/2026-11-23-v0.1.5-secret-lifecycle.md);
v0.1.6 itself was not installed natively.
Published v0.1.9 passed its corrected installer, private LAN HTTPS and persistence.
Its [native report](../tests/experiments/2026-11-24-v0.1.9-native.md) also preserves
rollout-adjacent browser failures/timeouts whose exact cause remains unconfirmed;
the resumed normal browser phase passed. These observations do not establish
uninterrupted rolling HTTP service. Published v0.1.10 completed the named native
recovery/disclosure/retention gate. Its first immediate route-removal check and a
post-cleanup login timeout remain distinct, cause-unconfirmed observations.

The [controlled evaluation](../tests/experiments/2026-11-26-core-evaluation.md)
now retains repeated API/manual-Helm timings, idle/load counters, six complete
HTTPS load traces, three verified cold/cached pull pairs and request continuity.
An app trace observed eight failures during rollout but none during the broker
outage. The source chart's five-second shutdown delay passed the direct native
comparison (three rollouts, 375/375 requests). This does not retrospectively pass
the v0.1.10 trace or establish a cause for the older login timeout. Initial route
404s remain subject to bounded convergence; Pod readiness is not gateway acknowledgement.

Published v0.1.12 completed the routing correction: three update/rollback/restart
trials and the broker-outage case passed 2,400/2,400 app requests, steady Go/Nginx
load passed 2,400/2,400 and unhealthy-update observation passed 660/660 while v2
was restored after the real 300-second deadline. Trusted browser, omitted-resource
defaults and original session/identity/configuration retention through same-version
rerun and reboot passed. The [native report](../tests/experiments/2026-11-27-v0.1.12-native.md) retains all results.
The original v0.1.11 trace remains failed; the controlled source study does not
retroactively establish its exact internal timing or explain older login timeouts.
Published v0.1.15 completes the additional LAN-first native/browser gate. The
[administrator acceptance](../tests/experiments/2026-12-08-home-onboarding-acceptance.md) completes its manual follow-up on 2026-12-08.
The original M0–M4 baseline remains complete. The timed human Helm/UI comparison
was replaced by a functional walkthrough; no human operator-time or comparative
usability result is claimed. Public routing, application-volume acceptance, verified backup/restore and upgrades
retain separate versioned boundaries; published M5 A/B acceptance is recorded below.

## Verification available

- The [M5 C source report](../tests/experiments/2026-12-12-m5-c-source.md) records
  implementation `77b7d96bcd2937705247db50db278431f71ac4b5`, all 151 Python
  regressions, five automatic PR checks and the complete 38-case E2E run with
  zero failures, errors or skips. Downloaded artifact `16618769173` matched
  SHA-256 `a7656a07786cbd042cc5d5b782e0e9cb1e085a65d93cf41151aded7c0b1d8ec6`.
  Real K3s fencing and the Linux age/SQLite/file SIGKILL-recovery sandbox passed;
  the sandbox models service control. The later
  [v0.1.19 native record](../tests/experiments/2026-12-13-v0.1.19-native.md)
  verifies publication, native interruption/reboot/resume, encrypted backup and
  independent off-device copying; AC09 is accepted. Physical replacement-storage
  restore is deferred to final project validation; AC10–12 remain open.

- The [v0.1.17 native record](../tests/experiments/2026-12-11-v0.1.17-native.md)
  verifies published B reuse with original SQLite/files, failed-deployment retention,
  ownership/consumer guards, durable deletion across real broker SIGKILL, actual
  backing-directory removal, normal trusted browser flow and unrelated-data
  preservation. Same-version rerun and actual reboot retained identity/history/data.
  One healthy reference app and two erased-volume tombstones remain; administrator
  B manual acceptance was reported on 2026-12-12. No new platform fix or release is required for
  the evidence documentation.

- The [v0.1.16 native record](../tests/experiments/2026-12-08-v0.1.16-native.md)
  verifies fresh published HTTPS installation, real Mac storage UI, independent
  SQLite apps, data/identity retention through lifecycle/restoration/recovery,
  same-version rerun and actual reboot, retained deletion and stateless compatibility.
  Original sessions survived maintenance and were then revoked. A healthy
  persistent demo and one retained test volume remained at that recording. The
  [publication record](../tests/experiments/2026-12-08-v0.1.16-publication.md)
  verifies release E2E 33/0/0 and all native bundles/assets. The
  [2026-12-09 administrator report](../tests/experiments/2026-12-09-m5-a-manual-acceptance.md)
  accepts the preserved A scenario. This is historical v0.1.16 evidence; its test
  installation/data were later archived and reset with explicit approval.
  Archive restoration and upgrades were not tested.

- The [2026-12-08 administrator acceptance](../tests/experiments/2026-12-08-home-onboarding-acceptance.md)
  records the overall completion report for the remaining manual checklist and
  issue #16 review. It is reported acceptance, not a new agent-observed run or a
  fabricated per-step dataset. Historical native failures and raw results remain unchanged.

- The [v0.1.15 native record](../tests/experiments/2026-12-07-v0.1.15-home-native.md)
  records exact first-attempt published assets, both Pi/Mac browser workflows,
  reinstall/reboot retention and owned cleanup. Release source `15f21a3` passed
  five fast checks; downloaded release artifact `16051364314` matched SHA-256
  `3d9f449aa2a9ca5c090aeae7c2747728202bc4bc5d20c6b2919fd2578e5c24bc`,
  strict 29/0/0, both home profiles and 116/116 legacy HTTPS observations. Human
  manual/independent-client acceptance and full M7 remain outside those results.

- The [home-onboarding source record](../tests/experiments/2026-12-06-home-onboarding-source.md)
  verifies the downloaded [29-case CI run](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/47216429357)
  at `a1e026d27f2f990395de3c86d42a9564f1959283`: zero failures/skips,
  both fresh home profiles, 115/115 verified legacy private-route responses,
  artifact digest/JUnit and all five fast checks. Subsequent helper selection
  hardening passed 123 Python regressions and syntax; the exact final feature-head
  gate is recorded on [PR #27](https://github.com/piotrek1459/k8s-internal-platform/pull/27).
  This source evidence does not establish native home-profile installation,
  physical multicast, Mac trust UI or reboot acceptance.
- The [v0.1.12 native report](../tests/experiments/2026-11-27-v0.1.12-native.md) accepts the unmodified published routing
  correction, repeated lifecycle/HTTP, load, failure restoration and retention.
  Release E2E passed 27/0/0 with 115 verified HTTPS observations. The administrator
  manual follow-up was later accepted in the 2026-12-08 administrator record.
- The [v0.1.11 native report](../tests/experiments/2026-11-27-v0.1.11-native.md) records unmodified published installation,
  omitted-resource default checks, embedded-chart request continuity, repeated
  measurements, retained identities/sessions across reinstall/reboot and cleanup.
  Release E2E passed 27/0/0 with 57 successful update/rollback HTTPS observations.
- The [2026-11-26 evaluation](../tests/experiments/2026-11-26-core-evaluation.md)
  retains the fixed plans, raw gzip traces, excluded collector attempts,
  native preset validation and old/source-chart rollout comparison. Evidence
  integrity and recomputation run on every PR. Historical reports retain the
  original unmeasured human fields; the current manual gate is functional.
  [Source CI](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/45832187594)
  passed 27/0/0, including 56 verified HTTPS requests across update/rollback,
  at runtime commit `2921645`; downloaded digest/JUnit/trace were verified.

- The [v0.1.10 native report](../tests/experiments/2026-11-25-v0.1.10-native.md) records unmodified installation,
  trusted LAN/browser/API transitions, all three forced restoration/verification
  failure variants, six actual replacements, unchanged failed/frozen evidence,
  controlled disclosure errors/file scans and original session/identity retention
  through reinstall/reboot. Downloaded release E2E verified **27/0/0**. Temporary
  faults/access were removed; one healthy LAN demo remains. Earlier helper
  failures and request-timeout observations are retained separately.

- The [recovery/security source report](../tests/experiments/2026-11-24-core-recovery.md)
  records four deterministic external crash barriers, failed restoration and
  verification across replacements for all three access transitions, controlled
  secret-disclosure failures and trusted source HTTPS transitions. The
  [full committed-source run](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/45453842119) passed **27/0/0** at
  `97b81c6`; downloaded artifact digest, JUnit and strict summary
  were verified, with all five fast checks green. Published v0.1.9 does not contain
  these changes; its successful native gate is separate.

- The [release compatibility follow-up](../tests/experiments/2026-11-24-private-lan.md#release-verification-compatibility-correction)
  records the failed v0.1.8 verification at `40f467a`: OpenSSL 3.0.13 returned
  success for a wrong hostname while the earlier PR job used Ubuntu 26.04.
  Corrected certificate verification passed **81 Python regressions and syntax**
  on OpenSSL 3.0.13/Ubuntu 24.04 and OpenSSL 3.6.2. PR Python checks now match the
  release runner. The subsequent manual dispatch published v0.1.8 successfully
  from `b3fe210`; its native results are recorded below.
- The [private LAN source report](../tests/experiments/2026-11-24-private-lan.md)
  records a focused 2/0/0 workflow and full clean-source **21/0/0** acceptance at
  `ddec3aa`, with downloaded JUnit/strict summary and artifact digest verified.
  Actual TLS/browser/update/rollback, cookie/CORS, source/route/Host/SNI and IPv6
  checks passed. The read-only native bundle-capability guard added afterward is
  covered by the 80-case Python suite; runtime/chart/E2E code is unchanged.
  Native LAN runtime acceptance subsequently passed in published v0.1.8.
- The [v0.1.8 native report](../tests/experiments/2026-11-24-v0.1.8-native.md)
  verifies separate-workstation normal CA/browser trust, UI/API application HTTPS,
  source/header/SNI/IPv6 isolation, same-version retention and automatic reboot
  recovery with original sessions/identities. Fresh installation and rerun exited
  0. Published `--check` incorrectly returned 1; the explicit-zero source correction
  passed all 83 Python regressions on OpenSSL 3.0.13/3.6.2, syntax and read-only Pi
  verification. Its subsequent published acceptance is recorded below.
- The [v0.1.9 native report](../tests/experiments/2026-11-24-v0.1.9-native.md)
  closes the installer/LAN cycle: all published read-only checks, fresh install,
  lifecycle, normal trusted browser/UI/API HTTPS and original session/identity/
  configuration retention through reinstall/reboot passed. The release artifact
  independently verified 21/0/0 E2E acceptance. Failed browser/probe attempts remain
  separate evidence with an unconfirmed cause. Temporary fixtures/access were
  cleaned up; one healthy LAN demo remains.
- The [published v0.1.7 native report](../tests/experiments/2026-11-23-v0.1.7-native.md)
  verifies fresh installation, lifecycle, diagnostics/drift, physical Secret cleanup,
  browser retry across replacement, same-version reinstall and reboot with original
  identities/HTTP preserved. Temporary administrative access was closed; one healthy
  owned demo remains. The test-state archive passed gzip integrity, not restoration.
- The [core resilience report](../tests/experiments/2026-11-23-core-resilience.md)
  records disposable-cluster acceptance while reference-host SSH was unavailable:
  actual workload-origin protected requests, lost committed response
  with real tag movement, and browser refresh during a running operation. The
  focused local run passed 4 tests with zero failures/skips. The full
  [clean-source GitHub run](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/45220381729)
  passed **20 tests, 0 failures, 0 skips** at `0a616fb`, with downloaded JUnit and
  the strict summary verified. These tests do not establish native Pi acceptance.
- Pull requests run uncached Go regressions, UI type checking/lint/build, OpenAPI
  validation, Python/shell checks and the chart lint/render/negative/synchronization
  matrix through `tests/run.py`. The fast jobs do not create a cluster.
- The real-cluster API/browser/bundle suite runs nightly at **02:00 UTC**, manually,
  and as a release gate. Status serialization and Pod replacement are required
  assertions. Unhealthy updates must restore the previous snapshot before unlock.
  Authenticated registry inspection and actual kubelet image pulls are covered.
  The [earlier 16-case source run](../tests/experiments/2026-11-23-v0.1.4-and-diagnostics.md#executed-source-verification)
  includes bounded logs/events, hostile-text escaping and owned drift repair.
  The [earlier 15-case source run](../tests/experiments/2026-11-23-core-acceptance.md#migration-and-blocked-deployment-follow-up)
  also verifies runtime SIGKILL during a pending first install, durable blocking,
  independent queued browser work and supported blocked-first-deployment removal.
- `tests/e2e/native.py` exercises a published ARM64 release on an explicitly
  selected installation through loopback SSH forwards. It creates an administrator
  only with `--setup`, retains private local credentials and one owned test app,
  supports post-reboot verification with `--resume`, and optionally checks the
  unprivileged Nginx browser workflow with `--public-image` and owned diagnostics/
  drift/physical Secret cleanup with `--diagnostics`. The separate two-phase
  `--secret-cleanup-phase hold|resume` verifies native browser guards and partial
  cleanup across an operator-performed broker replacement.
- The [v0.1.5 report](../tests/experiments/2026-11-23-v0.1.5-secret-lifecycle.md)
  distinguishes published Pi lifecycle/diagnostics/reinstall/reboot success from
  failed v0.1.5 Secret cleanup and the subsequent source correction. Focused source
  browser/cleanup acceptance passed 5 tests with zero failures/skips. The full
  [clean-source GitHub run](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/45194804590)
  passed **17 tests, 0 failures, 0 skips** at `8804ced`, with downloaded JUnit and
  the strict summary verified. The correction introduced in v0.1.6 subsequently
  passed native v0.1.7 verification; the intermediate v0.1.6 release was not installed.
- The [v0.1.4 and diagnostics report](../tests/experiments/2026-11-23-v0.1.4-and-diagnostics.md)
  records the published Pi lifecycle/removal/reinstall/reboot and separate source work.
- The [v0.1.3 reference acceptance](../tests/experiments/2026-11-23-core-acceptance.md)
  records fresh installation, unpatched Nginx, reinstall/reboot and a manual Helm baseline.
- The [earlier reference Pi report](../tests/experiments/2026-11-22-raspberry-pi.md)
  records installation attempts, host prerequisites and executed release acceptance.
  The [manual-release report](../tests/experiments/2026-11-08-manual-release.md)
  and earlier [local lifecycle report](../tests/experiments/2026-11-08-local-workflow.md)
  remain historical evidence for their recorded source versions.

Exact suite commands and locations are in the [test guide](../tests/README.md).
Evidence from containers does not establish systemd, native Pi boot or storage
reliability. Measurements must record release/source, host, pins and conditions.

## Next implementation order

M0–M4 and additional LAN onboarding are accepted. M5 A/B and C native backup,
independently verified off-device copying and interruption/reboot/resume have
published evidence through v0.1.19. Physical replacement-storage restoration and
final AC10–12 acceptance remain deferred in
[issue #31](https://github.com/piotrek1459/k8s-internal-platform/issues/31).
M6 A is source/release/native validated through v0.2.1; the optional public gateway
is disabled again. B/C publication and internet attachment are deferred to a
subsequent iteration in [issue #40](https://github.com/piotrek1459/k8s-internal-platform/issues/40).
These scheduling decisions do not close either milestone or establish unexecuted tests.

The [M7 verification index](m7-implementation-plan.md#verification-by-increment)
links each distribution increment to its source, release and host evidence.
The guide review covers AC10. AC09 awaits the two deferred results.
The remaining checks in [issue #44](https://github.com/piotrek1459/k8s-internal-platform/issues/44)
can wait until final validation.

M8 is complete. The [operator confirmation](../tests/experiments/2026-12-18-v0.2.11-native.md#operator-acceptance)
on 2026-12-18 completed AC09, the final criterion in [issue #55](https://github.com/piotrek1459/k8s-internal-platform/issues/55).
The v0.2.11 results retain the initial registry DNS incident and the limits
of the retention test.

1. Retain one implementation PR → administrator merge/manual release → published
   validation per increment. Documentation-only changes require no release.
2. Return to **M6 B/C** when scheduled. Domain and provider selection, public
   connectivity, outside-LAN HTTPS and IPv4/IPv6 isolation remain open.
3. Follow the [final validation checklist](../tests/manual/final-validation.md)
   for native AMD64 installation (M7 AC06), the private GitHub Actions and
   GHCR deployment (M7 AC08), and physical restore with the source disconnected
   (M5 AC10–12). Use a fresh same-version backup of the final installation.
   Record the remaining evidence (M7 AC09) and prepare the baseline demo and
   project summary.

The [milestone checklists](milestones.md) retain the full M0–M8 project target.
The platform supports private LAN applications, persistence and optional
monitoring. The remaining M5–M7 checks cover physical recovery, public
hosting and deployment on additional infrastructure.
