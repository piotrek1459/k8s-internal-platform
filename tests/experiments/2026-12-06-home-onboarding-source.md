# Home onboarding source acceptance

Recorded: 2026-12-06 (Europe/Warsaw). This record concerns
[PR #27](https://github.com/piotrek1459/k8s-internal-platform/pull/27), the additional
LAN onboarding and UX follow-up in
[issue #16](https://github.com/piotrek1459/k8s-internal-platform/issues/16).
The original M0–M4 baseline remains complete through published v0.1.12.

## Verified clean-source run

[Run 47216429357](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/47216429357)
passed **29 tests, zero failures, zero errors and zero skips** at exact source
`a1e026d27f2f990395de3c86d42a9564f1959283`. The run completed on 2026-12-03;
its downloaded evidence was verified on 2026-12-06. All five fast checks passed
on that same source: broker format/vet/tests, demo regressions, Helm, OpenAPI and
UI type-check/lint/build.

Artifact `15781034975`, `e2e-results-47216429357-1`, matched GitHub's archive digest
`sha256:edecceaf32db961de01ae60936ed75e76d9eb45ee15fa79afa9ab1e892a63888`.
JUnit counts and individual outcomes were independently checked with the strict
nonempty, zero-failure/zero-skip summary. Both required home cases are present.
The [machine summary](2026-12-06-home-onboarding-source.json) retains case names,
home checks, evidence hashes and the acceptance boundary. The original sanitized
download is retained privately under `.local/lan-feature/ci-47216429357/`; GitHub
artifact retention is seven days. Credential files and raw keys are excluded.

## Exercised behavior

The suite builds the platform and runs real K3s, Traefik, Avahi, libc lookup and
Chromium on an isolated container network. Each home profile uses an owned fresh
metadata PVC for actual first-administrator setup. Invalid setup codes are refused,
the installer-issued code creates the administrator, and replay returns 401.
Restoring the original profile checks its original account, active applications,
session and metadata PVC identity. This external fixture adds no product reset API.

Both `home-http` and `home-https` passed:

- Ordinary non-loopback HTTP or trusted HTTPS browser access. Home HTTPS trusts
  only the isolated test CA in the client OS/NSS store. No home-profile resolver
  override, SPKI pin or certificate-ignore flag is used.
- UI deployment with automatic LAN names, actual app HTTP, update, rollback,
  restart, scale, stable URLs, deletion and retained history.
- Host-only cookies, app-origin refusal, unknown/forwarded-host boundaries,
  independent management/application policies, actual-source restrictions,
  forged-header refusal, self-lockout prevention and live gateway acknowledgement.
- Real name conflict and recovery without reallocation, restricted Kubernetes
  permissions and unprivileged discovery-agent restart without app Pod replacement.

HTTPS additionally passed forced near-expiry leaf renewal, unchanged CA identity,
matching live peer fingerprint and unchanged application Pods. Saved process
snapshots showed Running broker/gateway Pods with zero container restarts at
collection; that is bounded evidence, not a general availability guarantee.

The existing lifecycle, crash/restoration/disclosure, private-image, diagnostics
and packaged-install cases remained required. The legacy supplied-certificate
route test retained **115/115 successful verified HTTPS observations**. The Linux
CI bundle test installed the native AMD64 package on a second fresh cluster and
deployed, updated and deleted the demo without a registry. These are source/test
environments, not native Linux VPS or published Raspberry Pi acceptance.

## Final review follow-ups

Final review found that an adjacent `home.py` could override the helper embedded
in the checksummed release installer. A regression reproduced that selection;
another demonstrated that a source installer with no helper returned success.
Commit `bf971de` makes the embedded helper authoritative and refuses a missing
source-checkout helper. Both regressions failed before the correction and passed
after it. **123 Python regressions and shell syntax checks passed locally.**

The Network page also retained an old gateway confirmation after a failed refresh.
It now marks failed, invalid-time or implausibly future observations stale; a
successful refresh clears the refresh error without hiding mutation errors.
Both home browser fixtures require refusal of stale confirmation and recovery
after restoring the real API. These assertions are part of the final PR gate.

The full run recorded above predates these corrections. Final feature-head
checks, including another complete suite, are recorded on PR #27. This report does
not substitute an earlier source identity for that final gate.

## Failed attempts and scope limits

Earlier local full-suite acceptance failed on a missing-route probe executed
before verified gateway TLS readiness, and on a later login returning HTTP 502.
The latter cause was not established; neither observation is rewritten as a pass.
The route test now requires a positive verified transport control before demanding
a real HTTP 404. Home fixtures retain bounded process status before cleanup.

[Run 47205434235](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/47205434235)
failed because the container wrote its public app-identity record as root-owned
0600 on a native Linux bind mount. The runner could not read it, interrupting
cleanup and causing an ownership refusal in the next profile. Only that public
record is now readable by the host; credentials remain in separate private files.
No broad retry, generic transport-error acceptance or skip waiver was introduced.

The Pi is available, but this feature has not been installed through a new
published release. The remaining sequence is administrator merge, manual release,
exact asset/digest verification, then Pi/Mac validation. Physical multicast,
second-device access, native systemd, Mac trust UI, allowed/excluded peers,
same-version retention, real reboot and actual manual outcomes remain open.
Existing Pi applications and data must be inventoried before any installation;
cross-version/profile/address migration remains unsupported. No reset, merge or
release publication is implied by this source acceptance.
