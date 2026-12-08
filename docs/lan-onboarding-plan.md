# LAN-first installation and browser onboarding — implementation plan

Updated: 2026-12-08. Status: published v0.1.15 passed first-attempt fresh
HTTP/HTTPS Pi installation, normal Mac browser workflows and reinstall/reboot
retention. The installer now creates the CNI ownership prerequisite itself.
The [v0.1.15 native record](../tests/experiments/2026-12-07-v0.1.15-home-native.md) retains exact evidence and previous failed
observations. The remaining manual checklist was accepted in the
[administrator acceptance](../tests/experiments/2026-12-08-home-onboarding-acceptance.md) on 2026-12-08, completing issue #16 for the
recorded scope. The confirmation is administrator-reported, not a new agent run.
[Implementation details](home-network.md) record the contracts replacing routine
SSH/Kubernetes setup with installer-managed LAN access and browser app management.
The reference is Raspberry Pi 5/ARM64 and a Mac on the same home LAN.

## 1. Product contract and boundaries

The normal home workflow shall be:

1. Download a release and run its installer once on the Pi.
2. Open the address printed by the installer in a Mac browser.
3. Complete protected first-administrator setup and sign in.
4. Select **New application**, supply an inspectable image, confirm port/health
   settings and select **Deploy**. Local network access is preselected for web apps.
5. Select **Open application** using the automatically assigned address.
6. Update, roll back, scale, restart, diagnose and delete through the UI.

Routine use shall not require SSH tunnels, `kubectl`, Helm, OpenSSL, certificate
Secret creation or per-application hosts-file edits. SSH remains an installation
and recovery mechanism. Installer output shall provide the next browser action;
setup credentials shall not require searching broker logs.

Both HTTP and HTTPS home profiles are included. Public internet hosting remains
M6 work. Publishing an app later shall add an application route without exposing
platform administration, moving its workload or replacing the platform installation.
Application configuration may still need a canonical URL, trusted-proxy settings,
OAuth callbacks or secure-cookie changes when a public URL is added.

The existing automated system measurements and v0.1.12 acceptance remain historical
evidence. This new usability requirement adds implementation and acceptance work
for the new UX capability. The original M0–M4 baseline remains complete; prior
runs are not retroactively failed.

## 2. Installation profiles and defaults

The source installer implements the following interface; published v0.1.12 does
not support these profile arguments.

| Profile | Management access | Certificates/client preparation |
| --- | --- | --- |
| `home-http` | Selected private IPv4 address, port 8080. | No certificate or client trust setup; credentials and sessions are unencrypted on the LAN. |
| `home-https` | Installer-managed private hostname and HTTPS listener, port 8443. | Automatic private CA/server certificates and renewal; guided one-time CA trust per client device. |
| `ssh-only` | Existing loopback/SSH development and recovery path. | No LAN management listener. |

Implemented arguments: `--profile`, `--interface`, `--bind-address`,
`--management-cidrs`, `--application-cidrs`, and an optional listener-port override.
Normal installations shall not require a separate JSON file. The existing
`--lan-config` supplied-certificate mode shall remain supported with explicit
precedence/conflict validation; it shall not silently replace another profile.

An interactive installer on a Pi with one eligible private LAN shall recommend
`home-http`, display the unencrypted-connection consequence and selected network,
and allow `home-https` or `ssh-only`. Noninteractive installation shall require an
explicit profile. An ambiguous interface selection requires an explicit choice;
no private LAN on a VPS shall be guessed from Docker, CNI, VPN or metadata links.
There shall be no fallback to a public or wildcard listener.

The installer shall derive the real subnet from the selected interface prefix,
validate that the bind address belongs to it, detect occupied ports and check
required dependencies before mutation. It shall not assume `/24`, change router
settings, open public ports or silently choose another URL after a bind conflict.

Management and application allowlists are independent, initially set to the
selected LAN. Every permitted device may reach the login screen, but only the
administrator can manage the platform. LAN application visitors do not need a
platform account; application authentication remains the application's responsibility.
Internal-only applications remain available for backends.

IPv4 is the first acceptance target. Neither IPv6 listeners nor AAAA advertisement
shall be enabled until equivalent source restrictions and isolation are tested.

## 3. Addressing and browser isolation

HTTP management shall work at the printed IP URL without client DNS setup.
Application URLs shall use separate automatically managed names; paths beneath
the management origin and alternate ports on the same management IP are not an
application isolation design. Cookies are not isolated by port.

The selected domain-free discovery mechanism is Avahi mDNS, using an installation-specific
name prefix and exact per-application records, for example
`app-notes-kip-123456abcdef.local`. The installation identity and allocated names shall persist.
The existing `home.arpa` mode remains available for explicitly configured DNS.

A small discovery spike is required before committing to the publisher mechanism:
verify Avahi integration, exact record publication/removal, name collision handling,
Mac browser resolution, container/host interface boundaries and restart behavior.
A real Mac/Pi managed-name conflict/recovery test passed conditionally in the
v0.1.14 native record after separate host preparation; container resolver mocks do
not establish that result. Avoid a dependency on a third-party wildcard-DNS service.

mDNS requires compatible clients and working multicast on the local link. Guest
network isolation, blocked multicast and routed VLANs are outside the zero-setup
claim. Unsupported network conditions shall produce an actionable connection
status; the UI shall not report a client URL as verified merely because a Pod is
Ready. Managed DNS/custom domains can extend deployment environments separately.

HTTP administration shall use the IP origin as its initial canonical session
origin. Application hosts must never route to management, and requests to the
management IP must never reach an arbitrary app. An HTTP management DNS alias
requires a separate cookie-isolation review before enabling it. For HTTPS,
use host-only Secure/HttpOnly/SameSite cookies and evaluate the `__Host-` prefix.
Both profiles require strict Host/Origin checks and existing mutation-header
protection. Application requests must not receive platform session cookies.

Browser tests shall attempt cookie shadowing, app-origin API calls, forged Host
and forwarded headers, copied route ownership, unknown hosts and direct IP access
to app entrypoints. Different hostnames alone are not sufficient acceptance.

## 4. HTTPS and first-administrator setup

The installer shall generate private CA and leaf material, create owned gateway
configuration and arrange renewal automatically. Private CA keys shall stay in
root-owned host storage, outside ordinary broker-readable Kubernetes Secrets and
Helm values. Leaf keys belong only to the intended gateway Secret/mount.
The signing interface shall permit only owned management/application names;
it must not become an arbitrary certificate-signing API.

The proposed host integration agent shall have narrowly scoped responsibilities:
managed discovery records, permitted certificate issuance/renewal, and owned gateway
network-policy updates. It shall not accept arbitrary shell commands or Helm values.
Its identity, IPC/intent transport, Kubernetes permissions, systemd restrictions,
file ownership and cleanup rules shall be designed and reviewed during the spike.
The ordinary broker shall not gain unrestricted host access or cluster-admin.
Prefer existing host Avahi facilities over implementing an mDNS protocol stack.

A private CA cannot silently become trusted by a Mac or phone. The HTTPS flow
shall provide **Connect this device**, a public CA download, its fingerprint and
platform-specific trust instructions. The fingerprint must be compared with the
installer's trusted output or another already trusted administrator channel;
an unauthenticated download page cannot authenticate its own fingerprint.
If a plain-HTTP enrollment page is used, it shall expose only public enrollment
material. Passwords, setup codes, session cookies and management mutations shall
remain on verified HTTPS. Certificate-warning bypasses are not acceptance.

First setup shall require a high-entropy, expiring, single-use code delivered
through the installer terminal or a protected output file. No default administrator
password and no unauthenticated first-visitor claim are allowed. Installer-internal
retrieval must not expose raw broker logs or create a reusable public token endpoint.
Interactive output/file behavior must prevent CI logs from receiving credentials.
Same-version reruns of an initialized installation shall not create a new account
or reset its password. Existing bootstrap expiry/replay/concurrency guards remain.

The first feature release shall refuse profile/bind-address migration on an existing
installation, preserving its state and reporting the unsupported change. Safe
migration requires a separate design; this does not prevent adding public app
routes later.

Certificate identity and discovery configuration shall survive same-version
reinstall and reboot. Renewal must update the gateway without replacing app
workloads. Failure/expiry shall be visible in the UI and shall never downgrade
HTTPS to HTTP. Expired-CA recovery is a separate explicit administrator action.
An owned-domain/ACME profile is an extension; purchasing a domain or configuring
a DNS provider shall not be required for either home profile.

## 5. Components, contracts and persistent state

| Component | Planned changes |
| --- | --- |
| `installer/install.sh` and release packaging | Profile arguments, deterministic interface detection, preflight, automatic gateway/agent/PKI setup, protected setup-code delivery, printed URL and same-version retention. Pin/package any new dependency and record download requirements. |
| Platform Helm chart | Separate profile transport from application visibility, explicit private listeners/host routing, independent source policies, least-privilege agent integration and no public management route. |
| Broker/auth/API | Persist network profile and URL allocations, protected bootstrap, HTTP-compatible session/Origin behavior, managed route intents and bounded network-status reads. |
| Application chart/worker/verifier | Automatically allocated private routes and exact ownership; retain resource defaults, native Service routing, shutdown delay, frozen snapshots and verified compensation. |
| Web UI | Device connection/setup, generated URLs, default LAN web deployment, network status/access controls, profile-specific guidance and working HTTP-origin actions. |
| Discovery/PKI host integration | Publish only managed names on the selected interface, renew permitted certificates, report status and reconcile safely after interruption. |

Persist an installation ID, profile, schema/configuration version, interface/bind
address and subnet, listener ports, independent CIDRs, certificate identities,
discovery mode and URL allocations. Keep secret values outside ordinary metadata
responses. Add SQLite migrations transactionally where application/network state
belongs in SQLite; installer-owned root configuration remains separately owned.
Define one authoritative owner for each setting rather than two writable copies.

Proposed API responsibilities, with final schemas agreed before implementation:

- Extend authenticated `GET /api/v1/system` with effective profile, transport,
  canonical management URL and supported discovery/access capabilities.
- Add authenticated network-status reads for gateway, discovery, certificate
  lifetime and actionable failures. Do not equate server checks with client reachability.
- Add version-guarded access-policy updates for management/application CIDRs.
  Reject empty/broad invalid ranges and self-lockout in the first version;
  interface/address/profile migration remains an explicit installer/recovery operation.
- Permit create requests to omit a LAN hostname when managed discovery is enabled.
  Allocate and reserve it transactionally. Preserve explicit hostnames in supplied-DNS mode.
- Return the allocated URL and separate workload/route/discovery status through
  application details. URLs must remain stable through update/restart/rollback.
- Keep public exposure rejected until its separate implementation exists.

A worker crash after Kubernetes apply or before discovery/certificate completion
must reconcile the same frozen application and route identity. Cleanup must remove
only owned names, routes and certificate references after tracked deletion, while
retaining history. Ambiguous ownership is blocked rather than overwritten.

## 6. Browser experience and documentation

The new user walkthrough shall contain the following visible actions:

1. Open the installer address. For HTTPS, finish **Connect this device** first.
2. Enter the installer setup code, choose a password and sign in.
3. Open **New application**, paste the published reference image, inspect it and
   confirm its listener/readiness settings. Image inspection cannot infer every
   application's runtime configuration; advanced settings remain available.
4. Leave **Local network** selected, enter an app name and select **Deploy**.
   No hostname, TLS Secret or DNS command is required.
5. Observe progress and select **Open application**. Reload details and retain
   the same app URL. Exercise Update, History/Rollback, Scale, Restart and Diagnostics.
6. Open **Settings → Network** for the selected profile, listener, independent
   access policies, device trust and connection troubleshooting.
7. Delete the test app and verify its route disappears while history remains.

The UI shall generate idempotency keys on ordinary HTTP LAN origins without
relying on secure-context-only `crypto.randomUUID()`. Use an appropriate
cryptographically random alternative; do not replace it with `Math.random()`.
Test actual HTTP origins distinct from localhost, plus the trusted HTTPS profile.
Existing workload log escaping, Secret handling and disclosure controls remain.

The [manual walkthrough](../tests/manual/README.md) follows the implemented UI
flow. Operator/native checks live in the [acceptance runbook](../tests/manual/native-acceptance.md);
the [v0.1.12 operator procedure](../tests/manual/operator-v0.1.12.md) remains
explicitly historical. Actual administrator outcomes are still required.

## 7. Implementation order and PR scope

Prepare one coherent feature PR with incremental, reviewable commits:

1. **Discovery/security spike and contracts:** select and prove the host
   integration mechanism locally, define profile/schema/ownership and fail-closed
   behavior, and document native-only uncertainties.
2. **Installer and packaging:** profile parsing, network selection, deterministic
   preflight, owned gateway/agent provisioning and installer configuration retention.
3. **Bootstrap and trust:** secure setup-code delivery, HTTP/HTTPS auth behavior,
   automatic PKI and device enrollment, renewal/failure reporting.
4. **Application networking:** durable name allocation, publisher reconciliation,
   route/certificate lifecycle, independent access policies and ownership guards.
5. **UI:** onboarding, HTTP-compatible actions, auto LAN URLs, network settings
   and useful connection states without implementation commands.
6. **Regression and clean-build E2E:** both profiles, failures/isolation, interruption,
   same-version retention and existing lifecycle/security suites.
7. **Documentation:** short install/browser guide, image sources, click walkthrough
   and separate operator/native acceptance checklist matching actual behavior.

Do not enable a half-complete default profile in a published release. If the spike
shows that the proposed boundary is too large or does not preserve isolation,
revise the design/PR boundary before implementation rather than weakening checks.
Public hosting, application storage and cross-version upgrades are not bundled
into this feature PR.

## 8. Isolated source validation

| Layer | Required evidence |
| --- | --- |
| Installer regressions | Explicit/default profile choices, interface ambiguity, non-/24 prefixes, public/wildcard refusal, occupied ports, missing dependencies, invalid CIDRs, rerun preservation, failed-step retry and no unrelated-host replacement. |
| Go/auth/store/worker tests | Transactional allocation/migration, code expiry/replay, origin/cookie profile rules, ownership, failed certificate/discovery apply, stale policy version, interruption and tracked cleanup. |
| Chart checks | Listener/interface/IPv6 policy, source restrictions, host routing, least privilege, correct transport/cookies, Service upstreams and absence of public management routes. |
| Browser E2E | Actual non-localhost HTTP navigation and all mutation actions; ordinarily trusted HTTPS login and apps; no certificate-ignore flags; default LAN deploy without hostname entry; original URL after update/rollback/restart and owned deletion. |
| Network/security E2E | Allowed/excluded peers, forged headers/Host, app-to-management refusal, cookie isolation, enrollment without credential leakage, conflicting names and discovery/issuer failure recovery. |
| Distribution | Clean build/package of both native architectures, installer/config compatibility and exact tested commit/image identity. Native AMD64 execution remains separately scoped. |

Containerized tests can prove protocol/contracts and process behavior, but cannot
establish native systemd, physical-LAN multicast, Mac trust UI or Pi reboot behavior.
Use isolated fixtures and retain failed observations; zero skips/expected-failure
waivers remain the source E2E acceptance rule. All five fast CI checks and the
extended full E2E suite must pass on the final feature head before merge.

## 9. Merge, manual release and later native validation

The agreed sequence is:

1. Implement and validate the feature locally/CI before native installation.
2. Prepare the feature PR with exact test evidence and remaining native gates.
   The administrator reviews and merges it.
3. The administrator manually dispatches Release
   from the intended branch HEAD. Neither PR nor merge publishes automatically.
4. Verify the exact published assets/source/image digests and CI artifact results.
5. Inventory the current Pi. Cross-version installation remains refused: use a
   fresh dedicated host or an explicitly approved reset. Do not assume permission
   to remove new administrator apps/data or claim backup restoration is validated.
6. Validate the unmodified published release on the Pi/Mac, record real results,
   update issue #16/docs and retain any failed observations.
7. Address a real failure with a scoped PR, administrator merge/manual release
   and renewed validation of that published correction.

PR #27 introduced the home profiles; v0.1.14 includes the Pod CIDR readiness
guard. Its first fresh HTTP install failed at Helm provisioning after
NetworkManager detached the provisioner's CNI veth. PR #29 adds persistent virtual
interface ownership before K3s starts. Both home-profile browser workflows and
operator checks passed after a **separate source host prerequisite**. That bounded
runtime evidence did not establish out-of-box acceptance of v0.1.14. Published
v0.1.15 subsequently passed both fresh profiles with the prerequisite absent;
this closes the corrective published fresh gate, retaining the earlier failure.

Native acceptance status:

- [x] Fresh HTTP/HTTPS acceptance of the corrective published installer with no
  owned NetworkManager configuration pre-created. **Evidence:** [v0.1.15 native record](../tests/experiments/2026-12-07-v0.1.15-home-native.md),
  both first attempts, normal Mac browser workflows and reinstall/reboot retention.
- [x] Real Mac protected setup, normal browser sign-in, public reference-image
  deployment and generated URLs without a tunnel or hosts-file edit.
  **Evidence:** v0.1.15 normal browser workflows on both fresh profiles.
- [x] Real Mac explicit CA trust, normal hostname-verifying HTTPS, actual app
  responses after update/rollback/scale/restart, tracked deletion and retained history.
  **Evidence:** v0.1.15 native UI and actual-response checks.
- [x] Independent policy/application-origin/forwarded-header checks and bounded
  IPv4 listeners. **Scope:** v0.1.15 Mac requests and host probes use separate addresses;
  the separate remaining-checklist gate was accepted by administrator report below.
- [x] Physical Mac/Pi managed-name conflict and original-name recovery, exact-SAN
  leaf renewal, issuer/expired-leaf rejection and discovery interruption/recovery
  without replacing app Pods. **Scope:** historical v0.1.14 controlled fixtures on
  the separately prepared host; not repeated as v0.1.15 executions.
- [x] Same-version reinstall, K3s restart and actual reboot retain original session,
  account, app/revision/history, installation/CA/name/URL/PVC identity and real app
  responses. **Evidence:** v0.1.15 original-cookie and identity checks on both profiles,
  with the host prerequisite supplied by the published installer.
- [x] Record failures/deviations and clean only owned temporary fixtures/access.
  **Evidence:** the v0.1.14 and v0.1.15 native records; archive integrity is not
  restoration proof.
- [x] Accept independent-client enrollment/access-policy checks within the remaining
  checklist. **Evidence:** the 2026-12-08 administrator overall completion report;
  additional device identities and raw traces were not supplied.
- [x] Administrator accepts the [manual scenario](../tests/manual/README.md) and
  final review on 2026-12-08. **Evidence:** the
  [acceptance record](../tests/experiments/2026-12-08-home-onboarding-acceptance.md),
  completing issue #16. Future feature scope is selected separately.

The original M0–M4 core baseline remains complete. Full M7 and M6 public exposure
are separate scope; green source tests do not waive native/manual gates.

## 10. Future public apps: preserve the boundary

Public hosting shall later configure a separate public ingress or outbound-tunnel
adapter and publicly trusted certificates. Only explicitly published application
routes may attach to it. Management shall remain private even for forged Host/SNI
requests at the public edge. Neither the management IP route nor internal APIs
shall be an allowed tunnel target selected by ordinary application configuration.

Local profile selection shall not force a platform reinstall when public routes
are added. In particular, adding public HTTPS does not encrypt an HTTP management
session. Applications needing Secure cookies, OAuth callbacks or HTTPS-only browser
features may require a canonical public URL or local HTTPS; the UI shall explain
this without silently rewriting the management profile. Private CA certificates
shall not be presented as publicly trusted visitor certificates.

## References

- [Multicast DNS, RFC 6762](https://www.rfc-editor.org/rfc/rfc6762): local-link discovery and client/network constraints.
- [Cookie isolation limitations, RFC 6265 section 8.5](https://www.rfc-editor.org/rfc/rfc6265#section-8.5): cookies do not isolate services by port.
- [Browser secure contexts](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts) and [randomUUID](https://developer.mozilla.org/en-US/docs/Web/API/Crypto/randomUUID): localhost and ordinary LAN HTTP have different capabilities.
- [ACME challenge types](https://letsencrypt.org/docs/challenge-types/#dns-01-challenge): future domain-based certificate automation.
