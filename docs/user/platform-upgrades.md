# Platform upgrade assessment and transaction

M7 A1's published v0.2.3 read-only assessment is accepted. The explicit A2
upgrade/recovery transaction includes an image-import correction in v0.2.5.
Post-commit resumption passed on v0.2.7. Ordinary installation refuses a
different installed version. A compatible assessment never starts the transaction.
Existing same-version reruns retain their documented behavior.

## Assess a target release

Use the target release's installer, native bundle and `SHA256SUMS`. The target
must include M7 compatibility
metadata; older assets do not gain it retroactively. A checkout is unnecessary.

On the installed Linux host, replace the version in the first command with the
published target. Download into a private version-specific directory:

```bash
PLATFORM_RELEASE=vMAJOR.MINOR.PATCH
case "$(uname -m)" in
  aarch64|arm64) PLATFORM_ARCH=arm64 ;;
  x86_64|amd64) PLATFORM_ARCH=amd64 ;;
  *) printf 'Unsupported architecture\n' >&2; exit 1 ;;
esac
umask 077
mkdir -p "$HOME/platform-upgrade/$PLATFORM_RELEASE"
cd "$HOME/platform-upgrade/$PLATFORM_RELEASE"
PLATFORM_RELEASE_URL="https://github.com/piotrek1459/k8s-internal-platform/releases/download/$PLATFORM_RELEASE"
curl --proto '=https' --tlsv1.2 -fLO "$PLATFORM_RELEASE_URL/install.sh"
curl --proto '=https' --tlsv1.2 -fLO "$PLATFORM_RELEASE_URL/SHA256SUMS"
curl --proto '=https' --tlsv1.2 -fLO "$PLATFORM_RELEASE_URL/platform-$PLATFORM_RELEASE-linux-$PLATFORM_ARCH.tar.gz"
awk '$2 == "install.sh"' SHA256SUMS | sha256sum -c -
```

After successful installer verification, run the assessment. Bundle checksum and
member validation are performed by the installer before assessment:

```bash
sudo bash install.sh --version "$PLATFORM_RELEASE" --check-upgrade \
  --bundle "platform-$PLATFORM_RELEASE-linux-$PLATFORM_ARCH.tar.gz" \
  --checksum SHA256SUMS
```

This command uses the files already downloaded. It does not fetch another helper
or bundle, install software, change network settings, stop services or create a
backup. Verified bundle extraction uses a temporary private directory that is
removed on exit. Installation/profile options cannot be combined with this mode.

Standard output contains the JSON assessment. Host-check diagnostics use standard
error. Exit status `0` means the checked inputs are compatible, `2` means the
installed-state/compatibility assessment is blocked, and `1` means the CLI, host
prerequisites or bundle verification failed before assessment.

| Result | Meaning | Next action |
| --- | --- | --- |
| `assessment: compatible-inputs` | The observed identities, pins, migration ledger and execution fingerprints match the bounded contract. | Check the transaction's supported-source matrix and prepare recovery material separately. |
| `assessment: blocked` | Source provenance, maintenance state, runtime inventory or compatibility could not be established. | Resolve the documented condition and repeat the read-only check. Never edit installed version markers to bypass it. |
| `upgradeAvailable: false` | This read-only command never authorizes or executes replacement. | Use the separate explicit transaction only with a protocol-capable published target. |

The first reviewed legacy source is exact published v0.2.1. Newer installations
retain their private `release.json`; unknown historical sources are refused.
The check also refuses same-version targets and downgrades; same-version
installation has its existing separate command.

## Managed state permissions

Private state uses an owner-only `0700` directory. Home profiles deliberately use
`root:kip-network` mode `0750`, allowing the restricted network agent to traverse
and read its configuration. That layout requires a regular root-owned
`home.json` in the same service group, mode `0640`, and a managed home profile.
Group writes, public access, foreign ownership/groups and symlinks are refused.

Published v0.2.3 corrects v0.2.2's rejection of the managed home directory and
passes [published-asset and native assessment validation](../../tests/experiments/2026-12-15-v0.2.3-upgrade-assessment.md)
against the reference v0.2.1 home-HTTPS installation. The
[earlier native record](../../tests/experiments/2026-12-14-v0.2.2-upgrade-assessment.md)
retains the original failure. Permissions on an existing installation shall not
be changed to bypass the checker.

The assessment is a point-in-time observation, without an exclusive maintenance
reservation. State may change afterwards. The transaction repeats checks
under its own lock, verifies frozen chart artifacts and captures a consistent
snapshot. Recovery must be demonstrated before acceptance. The existing M5 restore command accepts a
fresh same-version target and must not be used as an in-place downgrade.

[Issue #44](https://github.com/piotrek1459/k8s-internal-platform/issues/44) and the
[M7 plan](../m7-implementation-plan.md) track implementation and separate
source/release/native acceptance.

## Supported transaction boundary

Published v0.2.4 passes asset/release-E2E verification, but its first reference-Pi
preparation fails while importing a native-only recovery image archive. The
published resume command preserves the unchanged v0.2.1 source. The
[native record](../../tests/experiments/2026-12-16-v0.2.4-native.md) retains the
failure and diagnostic import result. [v0.2.5 verification](../../tests/experiments/2026-12-16-v0.2.5-publication.md)
covers the corrected publication. The [v0.2.5 rehearsal](https://github.com/piotrek1459/k8s-internal-platform/issues/44#issuecomment-7786954918)
passed upgrade, pre-commit restoration and reboot checks on the reference Pi.

**Hosts with older bundled apps.** The [v0.2.6 installer](../../tests/experiments/2026-12-17-v0.2.6-native.md)
can pass assessment and then fail during preparation if an application still
uses a `platform.local` demo image from a preceding release. If preparation
stops at `quiescing`, inspect `sudo platform-upgrade status`, run
`sudo platform-upgrade resume` and verify a completed `source` outcome and
application health. Keep the cached images. The [v0.2.7 installer](../../tests/experiments/2026-12-17-v0.2.7-native.md)
completed this upgrade using the retained images. No app redeployment was required.

| Installed source | Target | Required checks |
| --- | --- | --- |
| Exact published v0.2.1 reference installation | Published v0.2.5 | Assess and prepare the same-schema A2 transaction. Verify recovery, interruption handling and the preserved installation before proceeding. |
| Exact published v0.2.5 with its original six migrations | Published v0.2.7 with [machine tokens](machine-tokens.md) | Use the new release's installer, bundle and verifier. Check for `migration: 0007_machine_tokens.sql` and prepare a new recovery point. |
| Published v0.2.7 on the reference Pi | Published v0.2.8 | [Read-only assessment passed](../../tests/experiments/2026-12-17-v0.2.8-validation.md). No migration was requested and no upgrade was performed. The deployment client works with the existing broker. |
| Published v0.2.7 on the reference Pi | Published v0.2.9 | [Upgrade and live metrics validation passed](../../tests/experiments/2026-12-17-v0.2.9-native.md). The encrypted recovery copy was verified on the workstation. Both applications, claims, data and CA were preserved. |
| Published v0.2.9 on the reference Pi | Published v0.2.10 | [Upgrade and preservation checks passed](../../tests/experiments/2026-12-17-v0.2.10-native.md). No migration was required. The Pi retained both applications, their data and the original CA with monitoring disabled. |
| Published v0.2.10 on the reference Pi | Published v0.2.11 | [Upgrade and private monitoring checks](../../tests/experiments/2026-12-18-v0.2.11-native.md) verified both applications, their claims, data, administrator and CA. Monitoring remained disabled until explicit activation. |
| Other protocol-1 pairs | A newer compatible release with the same schema | Check every compatibility condition below. A matching version number alone proves nothing. |

The verified Pi sequence is v0.2.1 → v0.2.5 → v0.2.7 → v0.2.9 → v0.2.10 → v0.2.11. An installation
starting on the reviewed v0.2.1 source must pass through v0.2.5.
A fresh installation initializes the target schema directly.

The [M8 B maintenance contract](../../observability/README.md#monitoring-maintenance)
covers the [optional monitoring profile](../../observability/private-profile.md).
Both the v0.2.10 and v0.2.11 Pi upgrades used the lightweight profile.
Upgrades do not enable monitoring. Finish any interrupted provisioning or removal first. An
unrecognized controller or namespace requires an ownership check before retrying.

The first protocol supports the exact reviewed v0.2.1 source commit and installed
releases which retain `upgradeProtocol: 1` metadata. The target must also declare
protocol 1 and be newer, with identical architecture, K3s/Helm pins, ordered
SQLite migrations and application execution fingerprint. The sole schema
exception pins the v0.2.5 commit and old compatibility fingerprint, appends the
reviewed seventh migration and preserves the execution fingerprint. Only that
transition requires the held target to contain an empty new token table and one
additional migration record. When `migration` is null, the existing migration
ledger and token rows must be preserved. The transaction also checks the
remaining business data. Recovery before commit restores the source database
including its original credential state. Both source and target
bundles must match their checksums and metadata. The target's actual embedded
chart identity must match every frozen application revision.

Published v0.2.2 and v0.2.3 support assessment only. They cannot serve as
executable source/target pairs. Any other schema change
requires separate support. Profile/network changes, downgrades, K3s/Helm
changes, unmanaged controllers/storage and multi-node clusters remain refused.
Healthy workloads, bound storage claims, a configured administrator and enough space for cold state,
images, encryption and verification staging are required. Pending provisioning
must finish before preparation and is checked again after draining operations.

The corrected preparation path uses the verified source bundle for matching
images. A deployment may still pin a demo from an earlier release. For that
case, the exact digest must be present in the K3s containerd cache. Preparation
exports the native image locally and verifies its contents before stopping
writers. A missing digest aborts preparation. Other repositories still require
registry access by the frozen digest. Referenced registry content and
valid private credentials must remain available during preparation. Credentials
are passed through stdin, not command arguments or the journal. Native CPU
variants and root index identities are retained; index leaves must declare their
platform. Every blob is hashed, and the archive is imported before writers stop.
Recovery after preparation uses the retained archives without registry access.
Imports select the explicit native Linux platform and retain the original
repository names and root index identities.

Preparation causes downtime until commit or recovery. SSH and the host OS remain
available. New API writes/login are fenced; admitted work drains; app writers,
gateways, the host network agent and K3s stop. Recovery includes platform SQLite,
K3s state, application volumes, original helpers, source OCI bundle and an archive
of workload/system/gateway images. It does not depend on an unprotected image cache.

## Prepare a protected recovery point

On a separate trusted workstation, install `age` if necessary and generate a
private identity. Keep it off the Pi. Record the public recipient printed by the
second command:

```bash
umask 077
mkdir -p "$HOME/platform-upgrade-recovery"
cd "$HOME/platform-upgrade-recovery"
age-keygen -o identity.txt
age-keygen -y identity.txt
```

On the installed Linux host, download and verify the protocol-capable target as
in the assessment section. Set `PLATFORM_RELEASE` to that published target.
Download the installed source into a different directory. The first example
uses v0.2.1. For the later token transition set `PLATFORM_SOURCE=v0.2.5`,
use a distinct archive filename on both hosts and keep the first verified
recovery copy until the validation is complete.

```bash
PLATFORM_SOURCE=v0.2.1
PLATFORM_SOURCE_DIR="$HOME/platform-upgrade/$PLATFORM_SOURCE"
umask 077
mkdir -p "$PLATFORM_SOURCE_DIR"
PLATFORM_SOURCE_URL="https://github.com/piotrek1459/k8s-internal-platform/releases/download/$PLATFORM_SOURCE"
curl --proto '=https' --tlsv1.2 -fL "$PLATFORM_SOURCE_URL/SHA256SUMS" -o "$PLATFORM_SOURCE_DIR/SHA256SUMS"
curl --proto '=https' --tlsv1.2 -fL "$PLATFORM_SOURCE_URL/platform-$PLATFORM_SOURCE-linux-$PLATFORM_ARCH.tar.gz" \
  -o "$PLATFORM_SOURCE_DIR/platform-$PLATFORM_SOURCE-linux-$PLATFORM_ARCH.tar.gz"
```

In the verified target directory, replace `age1PUBLIC_RECIPIENT` with the public
recipient. The private key is never supplied to this command:

```bash
sudo bash install.sh --version "$PLATFORM_RELEASE" --upgrade-prepare \
  --bundle "platform-$PLATFORM_RELEASE-linux-$PLATFORM_ARCH.tar.gz" --checksum SHA256SUMS \
  --source-bundle "$PLATFORM_SOURCE_DIR/platform-$PLATFORM_SOURCE-linux-$PLATFORM_ARCH.tar.gz" \
  --source-checksum "$PLATFORM_SOURCE_DIR/SHA256SUMS" \
  --recovery-output "$HOME/platform-upgrade/recovery-upgrade.age" \
  --recovery-recipient age1PUBLIC_RECIPIENT
sudo platform-upgrade status
```

The output must show `state: awaiting-copy`, the transaction identity and encrypted
archive SHA-256. The recovery output must be new; choose another filename for a
later transaction. Local recovery material remains root-private. Do not start
K3s manually or edit the journal, release markers or maintenance fence.

## Independently verify the copied archive

On the trusted workstation, use the same target version and the Pi SSH address.
Copy the encrypted archive, download the target's standalone verifier and check
its checksum. `shasum` is available on macOS; Linux can use `sha256sum` instead:

```bash
PLATFORM_RELEASE=vMAJOR.MINOR.PATCH
PLATFORM_SSH=user@host
cd "$HOME/platform-upgrade-recovery"
scp "$PLATFORM_SSH:platform-upgrade/recovery-upgrade.age" recovery-upgrade.age
PLATFORM_RELEASE_URL="https://github.com/piotrek1459/k8s-internal-platform/releases/download/$PLATFORM_RELEASE"
curl --proto '=https' --tlsv1.2 -fLO "$PLATFORM_RELEASE_URL/upgrade-verify.py"
curl --proto '=https' --tlsv1.2 -fLO "$PLATFORM_RELEASE_URL/SHA256SUMS"
awk '$2 == "upgrade-verify.py"' SHA256SUMS | shasum -a 256 -c -
python3 upgrade-verify.py --archive recovery-upgrade.age --identity identity.txt \
  --expected-sha256 ARCHIVE_SHA256_FROM_TRUSTED_HOST_OUTPUT --receipt receipt.json
scp receipt.json "$PLATFORM_SSH:platform-upgrade/receipt.json"
```

The verifier decrypts into temporary private staging, checks every component,
source identity and both actual SQLite database copies, then exclusively creates
a private receipt bound to this transaction, target and encrypted archive. Wrong
keys, checksums and existing receipt destinations are refused. Temporary
plaintext is removed. Retain the encrypted copy and identity separately; the
receipt does not contain the decryption key. Its proof binds the verified archive;
physical device separation remains an operator responsibility, not remote attestation.

## Apply, resume and recover

On the Linux host:

```bash
sudo platform-upgrade apply --receipt "$HOME/platform-upgrade/receipt.json"
sudo platform-upgrade status
```

The original Helm values, network identity, CA and sessions are retained. The
target runs behind the write fence, with app and gateway writers held stopped.
Readiness works only for the upgrade marker; ordinary backup fencing remains
unready. Identity, chart/runtime inputs, PVCs, configuration and business data are
verified before a durable commit. After commit, traffic and workloads resume.
Normal observer-cache updates are excluded from business-data comparison.
User Secrets, Services, routes and bound PVC/PV mappings have separate content
and identity comparisons. Replica intent is restored while API writes remain
fenced. A durable `unfencing` phase then permits opening writes; resume from that
phase does not replay old replica settings or overwrite newly accepted updates.

On target failure before commit, the tool stops writers and restores the actual
source state, chart and helpers from the verified cold recovery point. Session
revocation belongs to fresh M5 disaster recovery; this in-place recovery preserves
the original session rows. Normal expiry still applies.

A failed target returns a nonzero command exit even when source recovery succeeds.
Run the following status/resume sequence to confirm the recorded source outcome
and finish any remaining journal archival before starting another maintenance task.

```bash
sudo platform-upgrade status
sudo platform-upgrade resume
```

Resume waits at `awaiting-copy`, cancels preparation if no target replacement
started, or restores source state after interrupted replacement/recovery. After a
durable target/source decision, it only finishes that decision. An explicit
pre-commit cancellation/recovery uses `sudo platform-upgrade recover`.
**Recovery is refused after commit**, so newly accepted writes cannot be rewound.
A Helm rollback alone is not the supported recovery procedure.

The startup guard checks the journal. During an uncommitted transaction, only a
live coordinator with the matching boot ID and process-start identity may start
K3s; the network agent remains blocked. A reboot or dead/reused PID invalidates
that permit. Existing running processes retain the persistent write fence; an
operator resumes over SSH. Corrupt state fails closed.

Mutating commands run in the transient `platform-upgrade.service` with
`KillMode=control-group` and no automatic restart. Coordinator loss therefore
terminates its Helm/age/export children before another transaction can use that
unit. An SSH client disconnect does not abandon the supervised coordinator.
`platform-upgrade status` reads the durable state without taking the writer lock.

Completion archives the upgrade decision and releases the shared maintenance
journal. Source recovery restores legacy startup guards when needed, so the
original source maintenance tool and same-version installer remain usable. The
separate stable coordinator remains available for status and later transactions.
M5 and M7 commands refuse each other's unfinished work.

After resume, verify the latest accepted application revision and replica count.
Once validation succeeds, `sudo platform-upgrade cleanup` removes only the
completed transaction's local staging. Keep the independently verified encrypted
archive according to the backup policy.
