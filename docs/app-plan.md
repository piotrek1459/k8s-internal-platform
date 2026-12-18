# Application platform plan (index)

Updated: 2026-12-17. Status: M0–M4 is complete, including retained functional,
recovery/security and system/resource evidence through v0.1.12. Published v0.1.15
passed additional LAN onboarding native acceptance; the remaining manual checklist
was accepted by administrator report on 2026-12-08. M7 A1 compatibility assessment
is [accepted through v0.2.3](../tests/experiments/2026-12-15-v0.2.3-upgrade-assessment.md);
the [native upgrade and recovery rehearsal](https://github.com/piotrek1459/k8s-internal-platform/issues/44#issuecomment-7786954918)
accepts AC02–04. [v0.2.6](../tests/experiments/2026-12-17-v0.2.6-native.md) publishes
[scoped machine tokens](user/machine-tokens.md). The [v0.2.7 Pi rehearsal](../tests/experiments/2026-12-17-v0.2.7-native.md)
verified the migration, post-commit resumption and scoped deployment,
accepting AC05 and AC07.
[M7 C validation](../tests/experiments/2026-12-17-v0.2.8-validation.md) covers
v0.2.8 publication and a private workstation deployment to the Pi. The
[final validation checklist](../tests/manual/final-validation.md) tracks the
clean AMD64 installation and the separate private GitHub Actions deployment.
[M8 A](../tests/experiments/2026-12-17-v0.2.9-native.md) passed publication and
reference Pi validation on v0.2.9. [M8 B](../tests/experiments/2026-12-17-v0.2.10-native.md)
passed the maintenance fixtures and lightweight upgrade on v0.2.10.
[M8 C and D](../tests/experiments/2026-12-18-v0.2.11-native.md) cover
opt-in private monitoring and its measured cost on the v0.2.11 Pi.
[Operator acceptance](../tests/experiments/2026-12-18-v0.2.11-native.md#operator-acceptance)
completed M8 on 2026-12-18. M7 acceptance remains open.
The original M0–M4 core baseline is complete. This document accompanies
[project-outline.md](project-outline.md), which preserves the original thesis
scope and supplied university requirements. The plan records target requirements and does not contain thesis chapters.
[Implementation status and next work](status.md) records current capabilities,
verification evidence and known gaps.

The rollout correction from PR #25 passed [published v0.1.12 Pi acceptance](../tests/experiments/2026-11-27-v0.1.12-native.md).
The [LAN-first implementation plan](lan-onboarding-plan.md) records the new HTTP/HTTPS
profiles, automatic app URLs and browser onboarding. Published native evidence
and the [administrator acceptance](../tests/experiments/2026-12-08-home-onboarding-acceptance.md) complete that additional UX follow-up;
the original core baseline remains unchanged.

The broker, Svelte UI, application/platform charts and unified local workflow are
implemented. Native installation, trusted LAN UI/API workflows, guarded recovery,
controlled disclosure checks and reinstall/reboot retention have published
v0.1.10 evidence. The newer [v0.1.11 report](../tests/experiments/2026-11-27-v0.1.11-native.md) accepts measured defaults,
repeated system measurements and reinstall/reboot retention, and retains the failed
application-rollout continuity trace (373/375). The
[local development guide](local-development.md) covers current execution and the
separate manual Helm baseline. The [milestone audit](milestones.md) separates
the completed M0–M4 baseline from additional UX and M5–M8 extension work.

This file is the **index**. The detailed plan is split across focused documents:

| Document | Covers |
| --- | --- |
| [m5-implementation-plan.md](m5-implementation-plan.md) | Accepted A/B storage and C native backup evidence; physical restore and final acceptance deferred, tracked in issue #31. |
| [m6-implementation-plan.md](m6-implementation-plan.md) | Active public-hosting plan, separate gateway, retained LAN access, mode prerequisites and serial acceptance in issue #40. |
| [lan-onboarding-plan.md](lan-onboarding-plan.md) | Installer-managed home HTTP/HTTPS contracts, accepted evidence and future public boundary. |
| [home-network.md](home-network.md) | Implemented profile/agent/PKI ownership, addressing, policies, failure behavior and API boundaries. |
| [status.md](status.md) | Current implementation, known limitations, verification boundaries and immediate next work. |
| [architecture.md](architecture.md) | System architecture: deployment targets, scope and delivery sequence, cluster layout, components, traffic paths, databases, permissions, and UI structure. |
| [api-and-data.md](api-and-data.md) | Application contract (inputs, health, scaling, storage), platform data model, and the HTTP API with examples. |
| [networking-and-security.md](networking-and-security.md) | Visibility modes (LAN first, public later), network isolation and verification, credentials, secrets, and backup/restore. |
| [operations.md](operations.md) | Reference hardware and limits, installer workflow, upgrade/uninstall, CI/CD, deployment execution/recovery/reconciliation, and observability profiles. |
| [milestones.md](milestones.md) | Implementation milestones M0–M8, task checklists, risks and scope boundaries, end-to-end workflows, validation and evaluation, open decisions, and source layout. |

## Product goal

The platform shall support installation on an administrator-controlled Linux
machine. A web UI shall accept a container image and the required application
configuration, then initiate deployment on that infrastructure. The platform
shall manage deployment, configuration, updates, recovery, and supported scaling.
Public application access over HTTPS is a planned capability.

The reference outcome is the public deployment of a separate application from
its published container image on the host running the platform.

**The platform itself and every application it deploys run in the same Kubernetes
cluster.** K3s is the selected Kubernetes distribution; local development uses k3d. The product gives the
administrator a managed application environment in an administrator-controlled
cluster, with application operations available through the platform UI/API after
installation.

The **Raspberry Pi 5 is the reference host for initial implementation**. A rented,
internet-facing Linux server (VPS or dedicated, typically AMD64) is a planned
additional deployment target. The architecture is independent of the host model;
target-specific validation remains required. See the
[deployment-targets note](architecture.md#deployment-targets-host-agnostic-by-design).

## Confirmed decisions

| Topic | Confirmed requirement |
| --- | --- |
| Deployment targets | Raspberry Pi 5 is the initial reference host; a rented internet-facing Linux server (VPS or dedicated, typically AMD64) is a planned additional target. |
| Reference host | Raspberry Pi 5, 8 GB RAM, 32 GB microSD, 64-bit Raspberry Pi OS. |
| Operator | One administrator: the person installing the platform. |
| Cluster topology | One shared cluster hosts both the platform and managed applications; initially one node runs the control plane and workloads. |
| Interface | A web UI is a core part of the product. |
| Application source | Public and private container images. |
| Operations | Application deployment, inspection, updates, scaling, and supporting recovery and lifecycle operations. |
| Traceability | Persistent configuration, deployment history, operations, and an audit trail. |
| Initial networking | Local development uses loopback forwarding. Published v0.1.15 provides installer-managed LAN HTTP/HTTPS and automatic app names; HTTPS requires client CA trust and browser LAN access. Public hosting remains M6. |
| Final networking | Public application access on the host through a connection method selected after network validation: direct ingress or an outbound tunnel. |
| Distribution | Installable GitHub releases for both ARM64 and AMD64. |
| Release initiation | Manual dispatch with a source branch (default `main`) and version. The selected branch HEAD is pinned for validation/builds; successful gates create the tag and release. PR, branch and tag pushes do not publish. |
| Working language | English for project documentation, code, and UI. |

The implemented choices are K3s/k3d, a Go modular monolith, SQLite metadata,
first-party Helm charts, and a Svelte 5/SvelteKit/TypeScript/Tailwind static UI.
The [UI decision](decisions/m3-ui-stack.md) supersedes the original React proposal.
The measured reference-Pi defaults/draining and routing checks were accepted
through published v0.1.12. Public hosting and complete production operation
procedures remain separate work.

The next app requires a database and/or uploaded files; M5 was selected as the
next extension on 2026-12-08. The confirmed validation fixture uses SQLite and
uploaded files in one HTTP container. The final application's database engine,
background jobs and traffic requirements remain separate decisions. The
[M5 implementation plan](m5-implementation-plan.md) defines storage/backup and
three sequential implementation/release/validation increments; live status is in
[issue #31](https://github.com/piotrek1459/k8s-internal-platform/issues/31).
M5 A/B are accepted; published v0.1.19 verifies C backup/off-device copying and
interruption recovery. Physical restore and final acceptance remain deferred to
final project validation. The [M7 plan](m7-implementation-plan.md) and
[issue #44](https://github.com/piotrek1459/k8s-internal-platform/issues/44)
track distribution. [Issue #55](https://github.com/piotrek1459/k8s-internal-platform/issues/55)
tracks the [M8 delivery order](../observability/README.md#m8-delivery-order). M6 A
remains validated and disabled by default; B/C public publication and internet
attachment are deferred to a subsequent iteration. Its [plan](m6-implementation-plan.md) and
[issue #40](https://github.com/piotrek1459/k8s-internal-platform/issues/40) separate
local gateway work from the still-unselected internet adapter.
The baseline demo/summary remains a
separate planned deliverable. Application data is separate from platform metadata.

## Scope at a glance

Full scope (M0–M8) remains the target. Milestones **M0–M4 define the core prototype**:
deployment, observation, updates, recovery, and durable platform state on the
reference host. This scope includes a required minimum evaluation of implemented
lifecycle operations: functional and failure scenarios, comparison with the
manual baseline, and measured deployment time and resource consumption. The
[minimum core evaluation](milestones.md#minimum-core-evaluation-m4) specifies the
required evidence.

Milestones **M5–M8 define extensions** for application data persistence, public
hosting, distribution, and extended observability and evaluation. These milestones
remain necessary for the applicable complete-product and release claims; they are
not prerequisites for starting the core prototype. Persistent platform metadata
and immutable application secret versions belong to the core. Application data
volumes are introduced in M5. Academic sufficiency must be assessed against the
agreed thesis requirements and cannot be inferred from a milestone label.

UI/API contracts, restart, verified failed-update restoration and private image
pulls are implemented. Bounded logs/events and owned-field drift reports are implemented in source.
Published v0.1.10 passed native private LAN administration and the controlled
failure/browser/security gate. The published defaults/routing and reference-host system evaluation passed through
v0.1.12. Published v0.1.15 and the 2026-12-08 administrator report complete the
additional LAN/native/manual follow-up. Manual releases and nightly/API/browser
acceptance are implemented.
The [status report](status.md#next-implementation-order) defines that order.
[Milestone acceptance](milestones.md#implementation-readiness-and-entry-criteria)
continues to require evidence for hardware, networking, failure recovery and
evaluation; existing code alone does not satisfy those requirements.

## Core acceptance follow-up

The [M0–M4 audit](milestones.md#implementation-readiness-and-entry-criteria)
records the completed core baseline separately from additional UX acceptance.
The onboarding follow-up is complete in
[issue #16](https://github.com/piotrek1459/k8s-internal-platform/issues/16), with the
[administrator acceptance](../tests/experiments/2026-12-08-home-onboarding-acceptance.md) distinguishing reported manual results from native observations.
Functional evidence is recorded in the [native report](../tests/experiments/2026-11-25-v0.1.10-native.md).
The [evaluation protocol](evaluation.md) retains completed resource/system
measurements. The additional [manual E2E walkthrough](../tests/manual/README.md)
records functional outcomes from installation through cleanup. The timed human
Helm/UI comparison was replaced on 2026-12-03; no operator-time or usability
measurement is claimed.
