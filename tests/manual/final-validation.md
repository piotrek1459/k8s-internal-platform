# Deferred validation

These checks can wait until the final project validation. Each remains open
until the corresponding GitHub issue contains evidence from the target host.
Record the first result and any retry separately. Exclude credentials, private
addresses, kubeconfigs, recovery keys and backup files from public reports.

| Check | Status | Evidence already available |
| --- | --- | --- |
| [M7 AC06 · native AMD64 installation](https://github.com/piotrek1459/k8s-internal-platform/issues/44) | **Deferred 2026-12-17 · not run** | The [v0.2.7 report](../experiments/2026-12-17-v0.2.7-native.md) verifies both release bundles and a working ARM64 Pi. Native AMD64 installation, networking and boot behavior remain unverified. |
| [M5 AC10–12 · physical recovery](https://github.com/piotrek1459/k8s-internal-platform/issues/31) | **Deferred 2026-12-13 · not run on replacement storage** | The Pi completed encrypted backup, independent off-device verification and interruption recovery. The original boot medium remained available. |

## M7 AC06 · Clean AMD64 host

- [ ] Select an approved clean, dedicated Linux systemd server with no existing
  K3s installation. Record the OS, kernel, `uname -m` (`x86_64`), RAM, disk,
  release and source commit. Restrict inbound traffic to the approved SSH
  source before installation. Keep management and Kubernetes ports private.
- [ ] Use only the selected release's published [installation procedure](../../docs/installation.md).
  Verify the checksums and record the selected Linux AMD64 bundle. Use
  `--profile ssh-only --check` first, followed by `--profile ssh-only` for
  the same version. Record the first attempt without any source checkout or
  local installer patches.
- [ ] Follow the [SSH browser procedure](../../docs/reference/installation-v0.1.12.md#4-open-the-ui-over-ssh).
  Complete setup, sign in and confirm readiness. Deploy the
  bundled v1 demo from `DEMO_V1_IMAGE` in `/etc/k8s-internal-platform/release.env`.
  Paste the digest in **New application** and select **Next** without registry
  inspection. Use port `8080`, readiness `/readyz` and **Internal** access.
  Record the successful operation, revision and [forwarded `/version` response](../../docs/reference/installation-v0.1.12.md#5-deploy-the-bundled-demo).
- [ ] After a controlled reboot, reconnect the tunnel. Verify sign-in, application
  history, the original digest and the live response. Confirm that no public
  administration endpoint was opened. Attach sanitized observations to #44.

## M5 AC10–12 · Source unavailable

- [ ] Follow the [backup and recovery procedure](../../docs/user/backup-restore.md)
  for a fresh backup of the installation under test. Verify the encrypted copy
  on a separate device before touching the original medium.
- [ ] With an approved maintenance window, preserve and disconnect the original
  boot medium. Restore on replacement storage using the same release and host.
- [ ] Complete the [recovery acceptance checks](../../docs/user/backup-restore.md#acceptance-still-required),
  including database records, file hashes, application access and reboot.
  Attach the results and any remaining exceptions to #31.
