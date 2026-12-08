# Home-network implementation and ownership

The home profiles add installer-managed LAN administration and app addresses to
the existing single-cluster platform. Source/CI results and native acceptance are
tracked separately in [status](status.md) and the [implementation plan](lan-onboarding-plan.md).
The [source acceptance record](../tests/experiments/2026-12-06-home-onboarding-source.md)
retains the 29-case result and exact artifact identity.
The [v0.1.15 native record](../tests/experiments/2026-12-07-v0.1.15-home-native.md)
accepts both first-attempt published installations, normal Mac browser workflows
and reinstall/reboot retention. The prior v0.1.14 fresh failure is preserved in
its historical report. The remaining manual checklist was accepted by the
administrator on 2026-12-08; the [administrator acceptance](../tests/experiments/2026-12-08-home-onboarding-acceptance.md) states its reported
scope and evidence limitations.

Installation and the [browser walkthrough](../tests/manual/README.md) are the
normal entry points. The [supplied-certificate mode](private-lan.md) remains an
operator option; it does not provision this host agent.

```mermaid
flowchart LR
    C[Permitted LAN client] -->|HTTP or trusted HTTPS| G[Private gateway on selected IPv4]
    C -. local multicast discovery .-> A[Host Avahi]
    subgraph H[Dedicated host]
        A
        N[Unprivileged platform-network agent]
        CA[Host-only private CA]
        subgraph K[One K3s cluster]
            G
            B[Broker and UI / platform-system]
            Q[(SQLite PVC)]
            P[Versioned policy and observed status ConfigMaps]
            T[Gateway leaf TLS Secret]
            W[Applications / platform-apps]
            G -->|exact management Host| B
            G -->|owned app Hosts| W
            B --> Q
            B -->|accept policy with version guard| P
        end
        N -->|read owned route chains| W
        N -->|reconcile / acknowledge| P
        N -->|DBus on selected interface| A
        CA -->|bounded exact-name signing| N
        N -->|replace leaf only| T
        T --> G
    end
```

## Transport, addressing and browser boundaries

`home-http` binds the selected private IP, normally port 8080. Management stays
on that IP origin; apps use separate flat names such as
`app-notes-kip-123456abcdef.local`. Cookies are not isolated by port, so apps do
not share the management IP origin. HTTP credentials/sessions are plaintext on
the permitted LAN; the UI and installer state that consequence.

`home-https` uses `platform-kip-ID.local`, normally port 8443, and
`__Host-platform_session` with Secure/HttpOnly/SameSite=Strict, path `/`, no Domain.
Applications use separate exact names. A CA is generated per installation and
explicitly trusted per client; the plaintext IP:8080 enrollment listener exposes
only connection/static assets and the public CA. Its fingerprint must be compared
with trusted installer output. HTTPS verification from that page checks actual
browser trust/name resolution without a certificate-warning bypass.

Flat names were selected because the default Linux `nss-mdns` minimal resolver
rejects deeper `.local` names. The installation suffix field `applicationDomain`
is a naming suffix, not a hierarchical DNS zone or `*.local` wildcard.
See the [upstream resolver limitations](https://github.com/avahi/nss-mdns#documentation).
No third-party wildcard-DNS service is used. IPv4 records are published on the
selected interface; managed AAAA/IPv6 listeners and routed multicast are outside
the first acceptance boundary. Guest isolation and incompatible clients can
prevent access even while the host reports publication.

The broker validates management Host/Origin independently of forwarding headers.
The gateway binds an explicit private IPv4 address and applies actual-source
allowlists. Management/application source policies are independent; the selected
LAN is an outer bound. Unknown application names have no management route. HTTPS
requires recognized SNI. Public application routing remains M6 work, with private
administration retained as a separate boundary.

## State and responsibility

| Owner | Authoritative state / permitted writes |
| --- | --- |
| Root installer | Profile, installation ID, interface/address/subnet, bootstrap file, host CA identity, systemd unit and scoped agent credential. Profile/address migration is refused. |
| Broker/store | Transactional application/name reservations and revision/operation history; managed flag is server-only and survives frozen snapshots. |
| Broker/network adapter | CAS update of `platform-home-access`; read access/status only in `platform-system`, with installation ownership checks. |
| Host agent | Validate owned Ingress/Service/Deployment chains; publish/remove exact names; issue exact management/app SANs from the retained CA; update only owned gateway/status ConfigMaps and fixed leaf Secret. |
| Gateway | Read-only scoped ingress resources, file policy and leaf key; exact management/app routing. |
| Browser | Explicit per-client CA trust and real client connection verification. Host readiness cannot establish every client's reachability. |

A dedicated single-node release `platform` in `platform-system` is enforced for
home profiles. Application resources use `platform-home`; the supplied-certificate
mode retains `platform-private`. Managed names derive deterministically from the
app name and installation identity, with a bounded hash suffix for long names.
Acceptance and reservation happen atomically in the existing store transaction.
Legacy `Managed=false` snapshots omit the new field, retaining their serialized
values and ingress class. No redundant SQLite settings authority is introduced.

The host CA key is root-owned, group-readable only to the dedicated `kip-network`
account in a restricted directory. It never enters Helm values, the broker Pod,
ConfigMaps or a broker-readable Secret. Leaf keys belong only to the gateway
Secret/mount and protected agent runtime. Root prepares dependencies and the unit;
the long-lived agent has no shell-command/API execution surface, cluster-admin,
app writes, arbitrary signer endpoint or gateway Deployment mutation permission.
It uses standard-library authenticated HTTPS to the API, not recurring kubectl
processes. Its service has no capabilities, no privilege escalation and a
read-only host filesystem with a private runtime directory.

The published installer uses its embedded helper, which is covered by the installer
checksum, even when a file named `home.py` is present beside the download. Source
checkout execution requires the repository helper when no copy is embedded.

The installer derives the node's reserved CNI bridge address from the single
managed Pod network. Only that exact address and the selected host IP may supply
the gateway client header for self-lockout checks. Application Pod addresses and
visitor-supplied forwarding headers are not trusted. The physical LAN must not
overlap the K3s Pod/Service networks.

Node `Ready` alone is not a Pod CIDR allocation barrier. The source helper polls
for that field with a 30-second readiness deadline before deriving the bridge
address. Each API read remains separately time-bounded. Missing allocation fails
with `managed_pod_network_not_ready`; multiple nodes and assigned unexpected
networks fail immediately. No guessed address or broader trusted prefix is used.
Published v0.1.13 predates this correction.

## Host-network ownership

A broad NetworkManager wired profile can match a newly created CNI veth. Native
v0.1.14 evidence captured `netplan-eth0` activating on the provisioner's veth and
detaching it from `cni0`, while other Pod interfaces remained bridged. Restoring
only that owned interface restored CA-verified API transport in the same Pod
namespace. Increasing Helm timeouts or resetting the firewall would not address
this observed cause.

The installer checks active NetworkManager before any K3s startup.
It atomically creates the exact root-owned `0644` file
`/etc/NetworkManager/conf.d/90-k8s-internal-platform.conf`:

```ini
# Managed by k8s-internal-platform: CNI interface ownership, schema 1.
[device-k8s-internal-platform-cni]
match-device=interface-name:cni0;interface-name:flannel.*;interface-name:veth*
managed=0
```

The exclusion reserves those virtual interfaces for Kubernetes CNI on the
**dedicated host**. Physical Ethernet/Wi-Fi profiles and the global unmanaged list
are not replaced. `nmcli general reload conf` applies the configuration without
restarting NetworkManager. An unchanged owned file is reloaded on retry to recover
from a prior partial failure. Inactive NetworkManager requires no mutation;
missing tools, unexpected service state and foreign/symlinked/writable files fail
before K3s startup. `--check` remains read-only. This follows NetworkManager's
[per-device ownership configuration](https://networkmanager.dev/docs/admins/).

Published v0.1.15 includes this preparation. The
[native record](../tests/experiments/2026-12-07-v0.1.15-home-native.md)
verified that each fresh profile began without the snippet, read-only preflight
left it absent and the published installer created it itself. Physical profile
files were retained; native CNI links and post-reboot ownership checks passed.
The earlier v0.1.14 prepared-host runtime results remain conditional historical
evidence and are not relabelled as fresh acceptance.

## Reconciliation, readiness and failure

The host agent reads the versioned policy and exact owned app route chains. It
rejects foreign ownership, selectors, backend references, name suffixes, classes
and entrypoints. Up to 256 owned app names are supported. Established DNS records
are retained through control-plane outages; invalid intent or lost Avahi access
is withdrawn and reported. Deletion removes only tracked names/resources.

HTTPS certificates have exact SANs for currently owned names and the selected IP.
Adding/removing an app or entering the 14-day renewal window issues a leaf from
the same CA. No broad wildcard is signed. Application workloads are not replaced
for certificate changes. An expired/lost CA is not silently regenerated.

ConfigMap/Secret projection and gateway reload are asynchronous. The gateway
watches the projected configuration directory so Kubernetes symlink replacement
does not leave a stale file watch. A stamped file
configuration carries the policy resource version and intended leaf fingerprint.
The agent probes the real listener; HTTPS verifies CA/name and actual peer DER
fingerprint. Only matching policy/certificate acknowledgement sets
`appliedVersion`. A generation retry handles a Secret projection that lags the
configuration reload. No insecure debug API is enabled. A saved policy is not
reported as applied prematurely; a published app link also requires a fresh
observation, matching policy version and exact app identity. Observations older
than 30 seconds are unavailable.

The protected setup file contains a high-entropy token and absolute one-hour
expiry. Broker restarts do not extend it. Root-only same-version `--renew-setup`
is refused once an account exists. Codes are printed only to a terminal and
never included in ordinary broker logs or enrollment responses. Reinstall never
resets an initialized administrator.

## APIs and validation

[OpenAPI](../api/openapi.yaml) defines public `GET /api/v1/connection` and `/ca.crt`,
authenticated `GET/PUT /api/v1/network`, profile transport and app discovery state.
Policy updates require mutation protection, a current resource version and 1–16
canonical distinct CIDRs within the selected subnet. Self-lockout is refused.
Public exposure remains unsupported by app mutation validation.

Fast checks cover allocation/auth, source identity/CAS, root helper failure guards,
PKI retention/SAN renewal, actual chart-to-agent ownership and narrow RBAC. Full
E2E adds real K3s/Traefik, Avahi, libc lookup, an HTTP insecure-context browser,
ordinary isolated CA trust, UI lifecycle and source-policy checks. No home-profile
certificate-ignore or host-resolver override is used. Chromium trusts the isolated
NSS CA; Node-based forged-header probes trust that same public CA through
`NODE_EXTRA_CA_CERTS`. The existing supplied-TLS
suite retains its separately documented SPKI pinning boundary.

[Native acceptance](../tests/manual/native-acceptance.md) separately covers systemd,
physical multicast/name collision, real Mac trust, same-version reinstall/reboot
and exact published assets. No container result closes those gates.
