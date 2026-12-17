# Example applications

The [HTTP demonstration application](http-demo/README.md) provides a minimal,
stateless workload for local deployment, update, and recovery scenarios.

Its healthy v1/v2 images and deliberately unready v3 image are built separately.
Development images are published only to the selected local registry. The manual
release bundles include native ARM64/AMD64 OCI archives for all three versions;
the [v0.2.7 Pi report](../tests/experiments/2026-12-17-v0.2.7-native.md) records
the native platform upgrade.

The [private CI example](private-ci/README.md) publishes the demo to GHCR from
a trusted application repository. A separate private runner deploys the digest
and follows the operation. The template is inactive in this public repository.
The [v0.2.8 workstation rehearsal](../tests/experiments/2026-12-17-v0.2.8-validation.md)
verified both scripts with a private registry and the reference Pi.

The demo is also used by the current broker lifecycle. Native builds and local
startup use `scripts/platform.sh`; the
[status report](../docs/status.md) distinguishes local evidence from target-host
and public-release acceptance.
