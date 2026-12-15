# Platform upgrade assessment

Cross-version installation remains unavailable. M7 A1 supplies a read-only
compatibility assessment; the executable upgrade and state-restoring recovery
transaction are the next increment. A compatible report does not authorize an
upgrade. Existing same-version reruns retain their documented behavior.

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
| `assessment: compatible-inputs` | The observed identities, pins, migration ledger and execution fingerprints match the bounded contract. | Retain the report for planning; wait for the supported upgrade transaction. |
| `assessment: blocked` | Source provenance, maintenance state, runtime inventory or compatibility could not be established. | Resolve the documented condition and repeat the read-only check. Never edit installed version markers to bypass it. |
| `upgradeAvailable: false` | No upgrade transaction is available, even when inputs match. | Continue using the installed release. |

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
reservation. State may change afterwards. A future upgrade must repeat checks
under its own lock, verify frozen chart artifacts, capture a consistent snapshot
and prove recovery before acceptance. The existing M5 restore command accepts a
fresh same-version target and must not be used as an in-place downgrade.

[Issue #44](https://github.com/piotrek1459/k8s-internal-platform/issues/44) and the
[M7 plan](../m7-implementation-plan.md) track implementation and separate
source/release/native acceptance.
