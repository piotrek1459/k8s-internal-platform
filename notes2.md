# Progress presentation — speaker notes

File: `presentation2.pptx` · 15 slides · target **9:30**, maximum **10:00**.

M0–M4 is the completed core baseline. LAN onboarding is additional UX work; M5–M8 are planned extensions. No new native pass or human productivity result is claimed.

## 1. Progress and scope — 0:20
Target elapsed time: 0:20.

Milestones zero through four form a completed, released and validated core. Current work adds features and improves user experience. This update explains why the platform is being built, what already works, how it is validated, how AI supports the work, and what the next milestones will deliver.

## 2. Why this platform is being built — 0:35
Target elapsed time: 0:55.

A container image does not provide an operated service by itself. Deployment still requires runtime configuration, health checks, routing, updates, recovery and a record of what changed. Repeating these steps manually increases operator effort and creates opportunities for mistakes. The platform packages the supported workflow behind a focused interface while building on Kubernetes and Helm. The intended result is a repeatable application lifecycle on infrastructure controlled by its administrator.

Sources: `docs/app-plan.md`, `docs/project-outline.md`, `docs/architecture.md`

## 3. Intended users and hosting settings — 0:30
Target elapsed time: 1:25.

The first setting is a home lab: someone already owns a Raspberry Pi or server and wants to run an application there. The second is private organizational infrastructure, including internal institutional services. The third is a self-managed Linux server or VPS. These settings share a need for infrastructure control. The Pi is the validated reference host; other targets and production environments have their own acceptance requirements.

Sources: `docs/app-plan.md`, `docs/architecture.md`, `docs/status.md`

## 4. Architecture and system boundary — 0:45
Target elapsed time: 2:10.

The platform and its managed applications run in one single-node K3s cluster. The platform namespace contains the Go API, Svelte interface, worker and persistent SQLite metadata. Managed applications have their own Services and Pods. An administrator submits an application change through the browser or API. The worker applies it through Helm and observes the outcome. Application visitors use the application route. Management and application traffic therefore have separate responsibilities, while both remain on the same administrator-controlled host.

Sources: `docs/architecture.md`, `docs/status.md`

## 5. Completed M0–M4 baseline — 0:45
Target elapsed time: 2:55.

The completed baseline covers five milestones. M0 established the reproducible development and reference-host foundation. M1 delivered the application chart and its probes, resources and ownership rules. M2 added the durable API, worker, revisions and persistence. M3 supplied the administrator interface, credentials, Secrets, history and diagnostics. M4 validated failure handling, recovery, continuity and retention. These capabilities are implemented and have released evidence. The current LAN onboarding enhancement adds a more convenient user experience without reopening the completed core.

Sources: `docs/milestones.md`, `tests/experiments/2026-11-27-v0.1.12-native.md`

## 6. Implemented application workflow — 0:35
Target elapsed time: 3:30.

The core workflow begins with image inspection and explicit application settings. A request is accepted durably and becomes a tracked operation. The serial worker applies its frozen specification through Helm and checks the resulting workload. The administrator can then inspect status, logs, events, history and drift. Updates, scaling, restart, rollback and deletion follow the same recorded-operation model. Failed changes have a visible outcome, and ambiguous recovery retains a mutation lock.

Sources: `api/openapi.yaml`, `docs/api-and-data.md`, `docs/status.md`

## 7. Evidence for the completed baseline — 0:40
Target elapsed time: 4:10.

The published v0.1.12 release gate contained twenty-seven passing end-to-end cases, with zero failures and zero skips. On the reference Pi, two thousand four hundred application requests succeeded in the recorded rollout and broker-outage experiments. Native checks also covered fresh installation, same-version reinstall and host reboot. The installer and images were the unchanged published assets. These are bounded results tied to recorded source and image identities; earlier failed experiments are retained, and new features receive their own validation.

Sources: `https://github.com/piotrek1459/k8s-internal-platform/releases/tag/v0.1.12`, `tests/experiments/2026-11-27-v0.1.12-native.md`, `tests/experiments/2026-11-27-v0.1.12-native.json`

## 8. Testing methodology — 0:45
Target elapsed time: 4:55.

Verification has three layers. Fast checks run on every pull request: unit and regression tests, API and chart validation, and UI checks. The end-to-end suite then builds a fresh environment and drives real API and browser workflows on K3s, checking actual resources and application responses. It runs nightly at two o’clock UTC, through manual dispatch and as a release gate. Finally, published assets are validated on the Pi. Failures and skips fail acceptance; sanitized results and exact identities are retained.

Sources: `tests/README.md`, `.github/workflows/e2e.yml`, `tests/e2e/acceptance.py`

## 9. Manual releases and reproducible artifacts — 0:40
Target elapsed time: 5:35.

Release publication starts with a manual workflow dispatch. The administrator selects a branch and version. The branch head is captured as a commit, and validation plus native artifact builds must succeed before publication. The release includes ARM64 and AMD64 bundles, an installer, documentation, a manifest and checksums. Source commits and image digests identify the delivered software. Merge, manual release and validation of the published assets form deliberate checkpoints in the engineering process.

Sources: `release/README.md`, `.github/workflows/release.yml`, `release/workflow.py`

## 10. AI configuration files — 0:35
Target elapsed time: 6:10.

The global AGENTS.md file defines the collaboration style and engineering rules: mentor-first guidance, explicit implementation requests, scoped changes, verification and honest reporting. Repository documents provide the architecture, scope, status and API contracts. Executable configuration adds pinned tool versions, Helm values and schemas, and CI workflows. Together, these files provide stable context for the assistant and concrete constraints for the work. Test execution provides the acceptance evidence.

Sources: `~/.codex/AGENTS.md`, `docs/app-plan.md`, `docs/architecture.md`, `api/openapi.yaml`, `dev/versions.env`, `deploy/helm/platform/values.schema.json`

## 11. AI-generated tests and debugging support — 0:40
Target elapsed time: 6:50.

AI drafts implementation changes and tests, including edge cases, retry behavior and complete workflows. It also supports systematic debugging: inspect logs and events, form a hypothesis, run a small distinguishing experiment, then add a regression. The rollout investigation is an example: Pod and proxy timing informed the move to stable Service routing, followed by repeated continuity checks. The project author remains responsible for architecture, review, merge, release and final acceptance decisions.

Sources: `tests/experiments/2026-11-27-rollout-routing.md`, `tests/experiments/2026-11-27-v0.1.12-native.md`, `tests/e2e/private_lan.py`

## 12. Current additional UX work — 0:40
Target elapsed time: 7:30.

The current enhancement improves installation and daily browser access. The intended flow is to install once, open the printed address, complete protected setup and deploy an image with an automatic LAN URL. Home HTTP offers immediate private-network access with its plaintext trade-off stated. Home HTTPS adds automatic private certificates and guided per-device trust. Management and application policies are independent. This is additional work in PR twenty-seven, with its own source, release and native validation gates.

Sources: `docs/home-network.md`, `docs/lan-onboarding-plan.md`, `https://github.com/piotrek1459/k8s-internal-platform/pull/27`

## 13. M5: persistent application data and recovery — 0:35
Target elapsed time: 8:05.

The platform’s own SQLite metadata already persists. M5 extends persistence to application data, such as a database or uploaded files. The initial design uses one retained volume per application and a single-instance update policy. Workload deletion should preserve the volume until a separate deletion is requested. Completion requires data to survive replacement and reboot, plus a verified backup and restoration procedure covering platform state, the cluster datastore and application data.

Sources: `docs/milestones.md#M5`, `docs/api-and-data.md`, `docs/operations.md`

## 14. M6: selected public applications — 0:45
Target elapsed time: 8:50.

M6 delivers the original end goal of making a separately built application publicly available from the same host. A selected ingress or outbound-tunnel path exposes only explicitly published applications. Domain and TLS setup depend on the network conditions. The management interface remains private, and application traffic continues to use the same cluster and workloads. Acceptance requires a real external client to reach the public application, while attempts to access management or private applications through that public edge are refused.

Sources: `docs/milestones.md#M6`, `docs/networking-and-security.md`

## 15. M7, M8 and the next execution cycle — 0:40
Target elapsed time: 9:30.

M7 extends the existing release foundation with additional host validation, supported upgrades and scoped deployment automation. M8 adds Prometheus and Grafana for metrics, Loki and Alloy for logs, plus bounded retention, alerts and measured resource overhead. The immediate sequence remains smaller: finish PR twenty-seven, obtain the author’s merge, publish manually, and validate the exact release on the now-available Raspberry Pi and Mac. The completed core remains available throughout; M5 through M8 are planned extensions.

Sources: `docs/milestones.md#M7`, `docs/milestones.md#M8`, `docs/status.md`

The speaking plan leaves 30 seconds below the maximum. Keep the two AI slides to about 75 seconds combined; keep roadmap details to the stated acceptance goals.
