# M6 — Public application hosting

Updated: 2026-12-17. Status: increment A source, v0.2.1 publication and reference-Pi
validation complete; B/C and complete M6 acceptance are deferred to a subsequent
iteration. M7 → M8 is the selected delivery order; see the
[M7 plan](m7-implementation-plan.md). [Issue #40](https://github.com/piotrek1459/k8s-internal-platform/issues/40)
owns delivery and M6-AC01–12 evidence; this document owns the design and sequence.

M0–M4 and additional LAN onboarding are accepted. M5 is implemented through
v0.1.19; AC01–09 are accepted in
[issue #31](https://github.com/piotrek1459/k8s-internal-platform/issues/31).
Physical replacement-storage restore and final AC10–12 acceptance are deferred
to final project validation. This scheduling decision permits M6 work and does
not establish a physical restore result. M7 implementation is published through v0.2.8.
[M8 observability and evaluation](../observability/README.md) is in progress.

## Goal and scope

An administrator shall deploy an HTTP application through the existing UI/API,
enable its public hostname and serve it over internet HTTPS. Administration and
private applications shall retain their private access boundary. On a home
installation, the existing application LAN address shall remain usable when
public access is added or withdrawn. Application visitor authentication remains
the application's responsibility.

The first implementation supports one selected internet connection mode. The
routing core is independent of that choice; both internet adapters are not
implemented simultaneously. Public signup, arbitrary TCP exposure, multiple
clusters, untrusted tenants, automatic domain purchases and a general provider
management console are outside this milestone.

## Confirmed inputs and unresolved decisions

| Item | Observed state / required decision |
| --- | --- |
| Reference installation | Pi 5, 8 GB RAM, 32 GB microSD; published v0.2.1, `home-https`; scoped A native validation passed. |
| Read-only host assessment | K3s and network agent active; completed maintenance journal; source still on microSD. Private IPv4 and global IPv6 addresses and both default routes observed on 2026-12-13. |
| Domain | No owned domain was reported. A controlled zone and public hostname are required before final publication. |
| Provider account | No Cloudflare account was reported. Acceptance of that dependency is unconfirmed; its absence is not a provider rejection. |
| Router / ISP | Router WAN address, forwarding, upstream NAT/CGNAT and incoming IPv4/IPv6 reachability remain unverified. Local addresses cannot decide these questions. |
| Selected public mode | Unselected. Local implementation/testing may proceed; internet activation requires the decision below. |
| External verification | An outside-LAN client is required, for example a phone on cellular. A host/LAN probe is insufficient. |
| Reference app | The bundled HTTP demo can drive initial tests. The final separate public application must be recorded before acceptance. Existing M5 persistence data is not automatically published. |

The assessment changed no host configuration, router settings, DNS, listeners,
accounts, platform data or boot media. Raw addresses and private host inventory
remain local; the [sanitized readiness record](../tests/experiments/2026-12-13-m6-readiness.json)
records the evidence and its limits.

### Internet mode decision

| Mode | Preconditions | TLS / routing ownership | Decision consequence |
| --- | --- | --- | --- |
| Direct ingress | Owned domain/DNS, a reachable address and verified inbound forwarding/firewall path. | The operator owns the ingress; cert-manager manages ACME certificates. | Avoids a tunnel provider. Port forwarding/host binding and IPv6 policy must be explicit; changing addresses need a documented DNS update process. |
| Named outbound tunnel | Explicit provider acceptance, provider-required domain/account setup, named tunnel and verified outbound connectivity. | Provider edge HTTPS and connector-to-public-gateway origin transport are separate boundaries. | Supports environments without usable inbound forwarding, with an account/provider dependency. Credentials and recovery responsibilities must be recorded. |

If Cloudflare is selected, its current public-hostname setup requires an account
and domain on Cloudflare. Explicit hostname routing and an unmatched-request
rejection are required by this design. Origin TLS verification remains enabled
when HTTPS is used. See [Cloudflare setup](https://developers.cloudflare.com/tunnel/get-started/)
and [origin configuration](https://developers.cloudflare.com/tunnel/configuration/).
For direct ingress, HTTP-01 validation uses inbound port 80; DNS-01 proves DNS
control but does not make an unreachable application reachable. See
[Let's Encrypt challenge types](https://letsencrypt.org/docs/challenge-types/)
and [cert-manager ACME](https://cert-manager.io/docs/configuration/acme/).

The mode decision records router/ISP observations, IPv4/IPv6 policy, DNS ownership,
TLS ownership and an external verification method. No router scan or opening of
ports is inferred from this plan. A temporary provider URL or local test domain
does not substitute for the accepted named-domain workflow.

## Cluster and traffic architecture

```mermaid
flowchart LR
    LAN[Permitted LAN client] --> Private
    Internet[Internet client] --> Mode{Selected mode}
    Mode -->|direct| Direct[Verified router or host attachment]
    Mode -->|tunnel| Edge[Provider HTTPS edge]
    Direct --> Public
    Edge --> Connector
    subgraph Cluster[One single-node K3s cluster]
        subgraph System[platform-system]
            Private[Existing private gateway]
            Public[Dedicated public gateway]
            Broker[Authenticated UI and API]
            Meta[(Platform SQLite PVC)]
            Connector[Optional selected tunnel connector]
            Private --> Broker
            Broker --> Meta
        end
        subgraph Apps[platform-apps]
            PrivateApp[Private application Service]
            PublishedApp[Published application Service]
            Volume[(Optional application data PVC)]
            PublishedApp --> Volume
        end
        Private --> PrivateApp
        Private -->|retained LAN route| PublishedApp
        Public -->|explicit public hostname only| PublishedApp
        Connector -->|tunnel origin| Public
        Broker -->|existing durable operation and Helm path| Apps
    end
```

The diagram shows logical paths. Only the selected adapter is installed. In
tunnel mode the edge reaches the optional connector, which reaches the dedicated
public gateway; no tunnel route targets the private gateway or broker. Direct
mode attaches verified public ports to the public gateway. Certificate components
and origin transport follow the selected mode and are not implied by the diagram.

### Component responsibilities

| Component | Planned responsibility |
| --- | --- |
| Root installer / platform chart | Own optional public configuration, exact component identities, pins, RBAC, TLS/connector references and transport attachment. Preserve existing home identity and private CA. |
| `platform-public` gateway | Serve only the explicit public class/entrypoint and managed application routes. Use a separate Deployment/Service and service account from `platform-private`. No management/enrollment/file-provider routes are imported. |
| Broker application/domain/store layers | Validate capability/hostname, reserve names atomically, create durable revision intent and freeze exact route configuration before execution. |
| Helm adapter and first-party app chart | Reconcile public and optional companion LAN routes to the existing owned application Service. Do not deploy another app instance or duplicate its PVC. |
| Cluster observation/recovery | Compare both route identities, class, entrypoint, TLS/Service mapping and ownership; remove obsolete owned routes during compensation/withdrawal. |
| Home network agent | Continue local discovery and local exact-name certificates. It receives no provider credential or public signing role. |
| UI | Show installer capability and missing prerequisites, public opt-in, both addresses and distinct workload/route/TLS observations. |

The repository currently rejects `exposure.mode=public`; the UI option is disabled.
Only LAN routes are generated. `platform-private` watches private classes and
includes a management file-provider route. Reusing its listener as a tunnel
origin would defeat the intended boundary. A dedicated controller is an
intentional additional component with measured resource cost.

## Route isolation contract

Public networking is absent by default. Local acceptance overlays may instantiate
the public gateway inside a disposable cluster without exposing a production
host. Production ingress/connector attachment is enabled only by explicit
installation configuration after its prerequisites are validated.

1. Use explicit `platform-public` IngressClass and public entrypoint selection.
   Watch `platform-apps` for public routes with bounded RBAC; do not grant the
   public account reads to management/private TLS or connector Secrets.
2. Resolve ordinary owned same-namespace application Services only. Refuse
   ExternalName targets, arbitrary cross-namespace resources, user-controlled
   annotation injection and unowned resource chains. A provider label selector
   is not sufficient access control for Services or Secrets.
3. Keep the public gateway's dashboard, management API and unused providers
   disabled. Unknown Host/SNI has no management fallback. Forwarded Host/Proto/IP
   fields do not authorize a private route; trusted proxy ranges follow the
   selected adapter rather than arbitrary client input.
4. Bind/expose only the selected protocol/address/ports. A global IPv6 address is
   already present on the reference Pi. AAAA omission alone is not protection:
   verify actual IPv6 listener/firewall behavior and administration rejection.
5. In direct mode, record public 80/443 attachment and host/upstream rules for
   private management, enrollment, SSH and the Kubernetes API. Preserve current
   permitted administration; do not silently rewrite an unrelated firewall.
6. In tunnel mode, allow only public application hostnames to the dedicated
   origin and reject unmatched names. Freeze the origin protocol, Host/SNI and
   trust configuration; do not accept disabled certificate verification as the
   completed HTTPS origin configuration.

Existing Kubernetes Ingress support is retained for compatibility with the
first-party chart. A Gateway API migration is separate work. Implementation uses
the exact pinned Traefik patch's supported options; newer documentation is not
proof that a flag exists or behaves identically in the current image. Relevant
upstream contracts are [provider selection](https://doc.traefik.io/traefik/v3.7/reference/install-configuration/providers/kubernetes/kubernetes-ingress/)
and [entrypoints/forwarded headers](https://doc.traefik.io/traefik/v3.7/reference/install-configuration/entrypoints/).

The [pinned v3.7.19 provider source](https://raw.githubusercontent.com/traefik/traefik/v3.7.19/pkg/provider/kubernetes/ingress/client.go)
also creates Secret informers for its watched namespaces. Standard provider use
therefore makes app-namespace Secret reads part of the controller's trust scope;
an Ingress label selector does not narrow that access. Increment A must record
and test the actual RBAC/watch set, deny management/provider credential access
outside it, and document this data-plane trust consequence. It must not claim
per-public-app Secret isolation from namespace-scoped RBAC. A stricter namespace
or certificate-projection design is required if that stronger boundary is added.

This contract protects the platform's routing boundary. It does not claim network
sandboxing of arbitrary malicious application code; untrusted tenancy and general
workload egress policies retain their separate scope.

## Increment A source implementation

[PR #42](https://github.com/piotrek1459/k8s-internal-platform/pull/42) passed
[39 source E2E cases](../tests/experiments/2026-12-13-m6-a-source.md), zero failures,
errors or skips, and all five fast checks. PRs #41/#42 are merged. Published
[v0.2.1 assets and 39-case release E2E](../tests/experiments/2026-12-14-v0.2.1-publication.md)
pass verification. [Native A validation](../tests/experiments/2026-12-14-v0.2.1-native.md)
passed the approved archive/reset, fresh installation, retention, normal browser,
isolation, enabled-gateway backup and actual reboot. The Pi remains on v0.2.1
with the optional gateway disabled again. Cross-version upgrades are unsupported.
B/C are deferred after the selected M7 → M8 work; publication mode/domain and outside-LAN acceptance
remain C prerequisites.

The optional root-chart `publicGateway` installs a separate `platform-public`
Deployment, ClusterIP Service, service account, class and read-only RBAC. It is
absent by default. It requires the existing installation identity and a separate
TLS Secret in `platform-system`; it has no host network, host ports, NodePort,
LoadBalancer or internet adapter. The file provider receives TLS configuration
only. The public controller watches the public class and labelled routes in
`platform-apps`, uses native Service routing and refuses ExternalName backends.
The [platform chart guide](../deploy/helm/platform/README.md) records the values,
resource requests and trust boundary.

Maintenance inventories the exact owned resource chain and public certificate
hash before accepting this gateway for a coordinated backup. Ownership, extra
routing configuration, changed exposure or expanded permissions cause refusal.
The existing snapshot format remains valid without a gateway; the optional
public descriptor binds its captured resource UIDs and installation identity.
Resume restores workloads, broker/private gateway, then the public gateway.
The encrypted Linux recovery fixture includes public configuration and dummy
leaf-key state in the server component. Its service control and Kubernetes
storage encoding remain modeled; it does not establish a native restore result.

`tests/e2e/public_gateway.py` installs both gateways in an owned disposable K3s
cluster. Low-level route fixtures test the foundation only; they are not broker
publication support. Public requests use a separate verified test CA. The case
covers routing/class/namespace/label and ExternalName refusal, unknown/private
Host/SNI, forged forwarding headers, real RBAC, retained private traffic/session/
metadata PVC, backend update, gateway restart and route withdrawal. An IPv6
client uses an owned loopback port-forward; native IPv6 internet attachment and
outside-LAN refusal remain increment C acceptance. API public creation still
returns `UNSUPPORTED_SPEC`; the UI remains disabled.

## Planned API and revision contract

These are proposed contracts for increment B, not implemented endpoints.

| Interface | Proposed behavior |
| --- | --- |
| `GET /api/v1/network/public` | Administrator-only capability/configuration summary and observed component/TLS conditions. Return disabled/missing prerequisites explicitly; expose no credential values. Infrastructure configuration remains installer-owned. |
| Existing `POST /api/v1/apps` | Accept public exposure only on a compatible explicitly configured installation. Retain `Idempotency-Key`, request validation and asynchronous operation semantics. |
| Existing `PATCH /api/v1/apps/{id}` | Enable/change/withdraw public intent using the current application version and idempotency guard; reconcile through the existing serial worker. |
| Existing app details/history | Show the frozen publication intent and current observations, including public and optional companion LAN addresses. Existing LAN/Internal response fields retain their meaning. |

Example planned opt-in:

```json
{
  "version": 7,
  "exposure": {
    "mode": "public",
    "hostname": "notes.apps.example.com"
  }
}
```

The hostname is canonical lowercase DNS beneath the configured owned public zone;
wildcards, URLs/ports, management/private names and conflicting ownership are
refused. Names are reserved transactionally across active, pending and retained
rollback references. An installation/network generation is validated before
apply and recovery; changing a domain or provider beneath existing frozen intent
must not silently redirect it. Live mode/domain migration is outside the first
release and requires explicit refusal or a separately designed transition.

On a home installation, a public revision freezes two route descriptors:
the public hostname and the existing/generated LAN companion. The local name is
server-derived, retained across transitions and unavailable as an arbitrary
client-supplied destination. Existing `Exposure.Managed` semantics must not be
overloaded to select a public controller. Legacy frozen LAN revisions without a
companion descriptor retain their existing interpretation.

Public app details use the public address as the primary `access.url` and include
the companion LAN address separately. Existing LAN-only responses remain
compatible. Returning to LAN withdraws the public route and retains its local
address, workload, volume and history. Route identifiers permit both routes to
coexist; the current drift/restoration assumption of at most one Ingress must be
updated. New and embedded chart copies, schemas and artifact/version tests must
remain aligned. Historical unavailable chart artifacts continue to be refused,
not replaced with the current chart.

Workload readiness, applied route, certificate readiness and external reachability
are separate observations. Timestamped component observations may become stale.
The UI must not translate a successful Helm operation, Ready Pod or local probe
into verified internet access. External acceptance evidence is recorded in the
experiment report; no arbitrary-URL probe endpoint is added to the broker.

## Installer, credentials and M5 compatibility

Public configuration is optional and disabled by default. Proposed installer
options select one mode and a public zone, plus protected dependency/credential
references. Final flag names belong to the selected adapter PR. Missing inputs
fail before replacing existing configuration; same-version reruns retain the
selected mode, private installation identity and approved trust.

Use a pinned multi-architecture public gateway and selected connector/certificate
components. Add dependencies only for the chosen mode. Record bounded CPU/RAM
and storage retention settings, then measure actual Pi overhead. Secrets are
created through protected files/existing dedicated Secrets and passed by reference;
provider tokens, DNS credentials and private keys never enter Helm values,
revision JSON, ordinary API responses or public logs. Broker RBAC does not gain
access to provider credentials or the private home CA key.

Maintenance refuses unknown controllers/namespaces. Increment A extends its
inventory, exact owned identities, snapshot validation and quiesce/resume ordering
for the public foundation. Adding a connector or certificate controller requires
further integration for the selected components. Retain rejection of foreign
controllers and active unowned work. Record certificate/account/route state in
K3s recovery data and installation-level configuration in owned host state.
Resume dependencies and gateway configuration in an order that cannot expose an
obsolete or private route. Sandbox restore must verify public/private ownership
and credentials by reference without logging raw values.

Provider-side state, domain ownership and externally revoked credentials are
external recovery dependencies; restoring a cluster cannot recreate them.
The final physical M5 rehearsal must use a newly verified same-version backup of
the final relevant installation. The existing v0.1.19 backup remains evidence for
that release and is not a cross-version upgrade or restore path.

Planning and increment A source checks perform no native installation/reset,
open no internet ports and change no DNS. Future native release installation must respect the current cross-version
refusal; a fixture archive/reset requires its established explicit authorization
and inventory. No physical media work is resumed by M6 planning.

## Delivery sequence and checks

| Increment | Reviewable implementation | Required evidence before the next implementation PR |
| --- | --- | --- |
| A — Public gateway foundation | Optional dedicated controller/class/Service/RBAC, gated route primitives, default absence and first maintenance integration. Broker/UI publication remains unavailable. | Rendering/ownership checks and actual disposable-cluster traffic verify public/private separation, forged headers/Hosts/SNI, missing TLS and explicit IPv6 behavior. Full strict source E2E, manual release and applicable published-installation checks. |
| B — Application publication | Proposed API/capability contract, atomic name reservations, frozen public/LAN routes, lifecycle/drift/recovery, dual-address UI and withdrawal. | Real API/browser workflows preserve LAN/session/PVC data, reject duplicate/configuration conflicts and verify crash/rollback/route removal. Full strict E2E and published native scope, with local-only internet prerequisites clearly identified. |
| C — Selected internet adapter and acceptance | One agreed mode, pinned TLS/connector dependencies, protected installer inputs, remaining maintenance integration, reference app and external walkthrough. | Selected adapter prerequisite/refusal tests; public TLS staging/production or provider edge/origin checks; outside-LAN positive/negative traffic, published Pi evidence and administrator acceptance. |

One implementation PR proceeds at a time: source verification, administrator
merge/manual release, then published-asset validation. Planning documentation
requires no release. If a necessary split changes these scopes, update the tracker
before proceeding. Existing nightly E2E remains at 02:00 UTC, with manual dispatch
and release gates. Tests remain in the existing Go packages, `tests/checks/`,
`tests/regression/` and `tests/e2e/`; no parallel test runner or new collection of
operator scripts is introduced.

The local matrix covers default absence; LAN/public/internal routing; private and
unknown Host/SNI; forged headers; namespace/backend ownership; TLS failures;
duplicate/retained names; publish/unpublish; unhealthy updates; stop/start;
gateway/connector outage; broker interruption; deletion and recovery; existing
persistent-app restrictions; and maintenance compatibility. Provider-free tests
use disposable names/certificates and require no live credentials or production
DNS. Their TLS and network boundaries are explicitly distinct from internet
acceptance. Source/release/native/external results are retained separately with
actual failures and zero automated skips or expected-failure waivers.

## User workflow and final acceptance

1. The installer configures the selected public mode after domain/connectivity
   prerequisites have been supplied. Existing private management stays usable.
2. In private **Settings → Network**, the administrator sees the public capability,
   selected zone and any missing component/TLS prerequisite.
3. In application creation or update, **Public internet** is selected and its
   exact hostname is reviewed. The home LAN companion is retained automatically.
4. The existing operation/history view records the accepted revision. Application
   details show both addresses and distinct workload/route/TLS observations.
5. An outside-LAN client opens the public URL over normal trusted HTTPS without a
   platform login. The external test also attempts private/management names and
   verifies rejection, including the supported IPv6 path.
6. Update, unhealthy update/recovery and public withdrawal are exercised. After
   withdrawal, internet routing is absent and the original LAN/data path remains.
7. Release/source/component pins, protocol boundaries, external outcomes and the
   administrator's actual walkthrough result are recorded against M6-AC01–12 in
   the tracker. M6 is complete only after those criteria pass.

M5 physical restore and final project review remain deferred. Completion of M6
source implementation or a provider-free lab run does not close either milestone's
unexecuted acceptance gates.
