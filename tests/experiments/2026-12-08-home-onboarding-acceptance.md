# Home onboarding — administrator acceptance

Recorded: 2026-12-08. **Issue #16 acceptance is complete.** The administrator
reported that all remaining validation had been completed and that everything
worked, and requested reconciliation of the issue and project status.

## Evidence and scope

The accepted release is [v0.1.15](https://github.com/piotrek1459/k8s-internal-platform/releases/tag/v0.1.15),
source `15f21a3453bddc01d3b11269e6711cc7f935e42a`, on the reference Raspberry Pi.
The [published native record](2026-12-07-v0.1.15-home-native.md) retains exact
asset/image identities, both first fresh profiles, normal Mac browser workflows,
original-session/CA/PVC/URL retention through reinstall and reboot, and cleanup.
Release E2E verified 29 tests, zero failures and zero skips. Earlier failed
v0.1.14 observations and conditional operator experiments remain unchanged.

Administrator confirmation received on 2026-12-08:

> i have validated everything everything works.

This confirmation is recorded as **administrator-reported acceptance of the
remaining manual checklist**, including the independent-client/access-policy
gate. It completes the [manual walkthrough](../manual/README.md) review for issue
#16. Per-step results, additional device/browser identities, new request traces
and timings were not supplied. None are invented or presented as independently
observed agent results. The [machine-readable record](2026-12-08-home-onboarding-acceptance.json)
retains this provenance and limitation.

| Acceptance gate | Recorded outcome | Evidence type |
| --- | --- | --- |
| Published first-attempt HTTP/HTTPS installation and native lifecycle/retention | Passed | Retained v0.1.15 native and release-CI evidence |
| Remaining manual UI workflow and final administrator review | Accepted | Administrator's overall completion report |
| Independent physical-client enrollment and access-policy gate | Accepted within the reported remaining checklist | Administrator report; device-specific evidence not provided |

The preceding regular-Chrome connection problem was resolved by enabling macOS
Local Network access and restarting Chrome; that limited result is retained in
the v0.1.15 native record. The current report records the later overall manual
acceptance, rather than treating the earlier connection alone as a full run.
No native rerun, host reset, workload change or cleanup is performed for this
status reconciliation. Existing administrator applications and data are preserved.

## Completion and remaining product scope

- M0–M4: complete for the original core baseline.
- Additional LAN onboarding and UX acceptance: complete for the recorded reference
  environment, with automated/native evidence and administrator-reported manual acceptance.
- M5 application persistence/backup, M6 public hosting and M8 extended observability:
  planned extensions; implementation has not started in this acceptance update.
- M7 distribution: partial. Release packaging and Pi installation are implemented;
  native AMD64 installation, supported cross-version upgrade/recovery, machine
  tokens and the private-path CI example remain outstanding.

PR #30 contains documentation and evidence only. Its merge needs no platform
release. The next work is a short baseline demo and project summary, followed by
design of M5, selected because the first real app requires a database and/or
uploaded files. No extension implementation is started here.
A successful functional walkthrough does not measure human productivity or
comparative usability. No such result is claimed.
