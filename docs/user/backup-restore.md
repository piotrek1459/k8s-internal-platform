# Coordinated backup and restore — M5 C

Status: published v0.1.19 passed [native backup, interruption/reboot recovery,
off-device copy and payload verification](../../tests/experiments/2026-12-13-v0.1.19-native.md).
Physical replacement-storage restoration and final manual acceptance remain pending in
[issue #31](https://github.com/piotrek1459/k8s-internal-platform/issues/31).
Published v0.1.18 introduces the command but [native backup preflight failed](../../tests/experiments/2026-12-12-v0.1.18-native.md)
on Kine's runtime socket and normal setgid volume directories. Published v0.1.19
corrects both. These instructions require that fix on a dedicated host.
Payload verification does not establish a successful physical restore.

The administrator deferred the reference-Pi physical rehearsal to final project
validation on 2026-12-13. Its result is **deferred / not run**; subsequent work
may proceed. The replacement-storage procedure below remains the final
acceptance task, followed by recovery verification and manual review.

## Supported recovery boundary

One root command, `platform-maintenance`, coordinates the metadata database,
K3s SQLite datastore/token/credentials, all bound platform/application local-path
volumes, host configuration and private HTTPS identity. Pending claims without
allocated storage are retained as Kubernetes intent. External/etcd datastores,
foreign controllers/namespaces/PVCs, cross-version restore, node-name or network
migration and populated restore targets are refused. Requested PVC capacity is
not a disk quota; preflight measures source files and actual free space. The
initial implementation conservatively reserves four times the selected data plus
128 MiB of free space for staging/publication; restore stages a private verified
copy and has a default 64 GiB payload cap (adjustable with `--max-bytes`).

The [M8 B maintenance contract](../../observability/README.md#monitoring-maintenance)
also covers two optional cold stores. The [full monitoring profile](../../observability/private-profile.md)
is disabled by default. A restore starts with an unused lightweight target. A matching
directory left by an earlier installation blocks replacement of a monitoring
store. An unexpected directory must be investigated before retrying.

Backup requires one configured administrator and no unresolved operations or
volume reclamation. It fences new API mutations, waits for admitted requests
and accepted work, takes a final inventory, stops writers and verifies process
and file-descriptor absence. The snapshot records the resulting recovery point.
The platform and applications have a maintenance outage; no availability SLA is
implied. Accepted work that cannot finish causes refusal, not silent cancellation.

Recipient encryption uses [age](https://github.com/FiloSottile/age). The private
age identity stays on the administrator's Mac/off-device storage. The Pi needs
only the public recipient for backup. The encrypted backup includes server tokens,
Secret state and host private keys; plaintext staging is private and removed on
completion/recovery. The tool does not add broker host access or a root API.
Internal file aliases are canonicalized. The exact root-owned Kine Unix socket
is runtime IPC and is omitted from preflight/snapshots; restore cannot materialize
that reserved path. Setgid/sticky directories retain their group-inheritance and
permission bits. Escaping links, directory links, other special files, set-ID
regular files and setuid directories are refused. Foreign changes to the cluster or
host storage during maintenance are outside the supported ownership boundary.

K3s requires its original server token with the datastore; stopping its service
alone does not stop its containers. See the official
[SQLite backup/restore contract](https://docs.k3s.io/datastore/backup-restore)
and [stopping behavior](https://docs.k3s.io/upgrades/killall).

## Prepare reference data in the browser

Use the exact bundled SQLite reference image from the C-containing release.
The installed image reference can be printed on the Pi without registry access:

```bash
sudo awk '/^PERSISTENCE_V1_IMAGE=/ {sub(/^[^=]*=/, ""); print}' \
  /etc/k8s-internal-platform/release.env
```

In the platform browser, select **New application**, paste that reference and
select **Next →** without image inspection. Use name `recovery-demo`, port `8080`,
readiness `/healthz`, **Local network**, and persistent storage `64Mi` at `/data`.
Select **Deploy**, wait for **succeeded**, then **Open application**. Save a note
named `before-backup`, upload a small text file and download it. On the Mac,
record the downloaded file's hash with `shasum -a 256 FILE`. Record the app URL,
application/volume IDs, claim UID and History entries. Leave the app running.
The [persistent-app walkthrough](../../tests/manual/m5-persistence.md) illustrates
these screens; its old release digests are historical and must not replace the
current release's image reference.

Complete backup and the verified off-device copy below. Then add a distinct
`after-backup` note/file and confirm they are visible before stopping the source.
Recovery must reproduce the first dataset and exclude these later writes.

## 1. Prepare the off-device key and destination

On the Mac, install age using its official installation instructions above.
In Bash, create a private identity once; do not overwrite an existing identity:

```bash
umask 077
mkdir -p "$HOME/.config/platform-backup"
chmod 700 "$HOME/.config/platform-backup"
age-keygen -o "$HOME/.config/platform-backup/identity.txt"
age-keygen -y "$HOME/.config/platform-backup/identity.txt"
```

Keep the identity recoverable independently of the Pi. Copy only the printed
`age1...` public recipient to the Pi backup command. A lost private identity means
the encrypted backup cannot be decrypted. Key rotation and scheduled backups are
not automated by this increment.

## 2. Create the encrypted backup on the Pi

Use the existing SSH/console administrator. Commands run on the Pi:

```bash
mkdir -p "$HOME/platform-backups"
chmod 700 "$HOME/platform-backups"
sudo platform-maintenance status
sudo platform-maintenance backup \
  --recipient age1_REPLACE_WITH_THE_PUBLIC_RECIPIENT \
  --output "$HOME/platform-backups/recovery.age"
```

Replace the recipient placeholder with the complete value. `status` prints the
release/source, architecture, node and installation identity; retain that output
privately with the backup. The destination and `.sha256` must not already exist.
Success prints the encrypted file hash/size and installation ID. Output files are
private; under `sudo` they are handed to the invoking administrator for transfer.
A completed backup on the same microSD is not off-device protection.

Only an exit-zero backup with its checksum sidecar is reported as published.
An interrupted command requires `resume`; a stray partial encrypted output must
not be treated as an accepted backup. Do not copy the temporary plaintext staging.

## 3. Copy and verify off-device

On the Mac, substitute the actual SSH account/host and source home path:

```bash
umask 077
mkdir -p "$HOME/platform-backups"
cd "$HOME/platform-backups"
scp piotrek@192.168.68.227:platform-backups/recovery.age .
scp piotrek@192.168.68.227:platform-backups/recovery.age.sha256 .
shasum -a 256 -c recovery.age.sha256
```

Keep this verified encrypted copy independently of the primary Pi storage.
Checksums detect transport/storage corruption; encryption does not prove sender
identity. Obtain the files/hash through the authenticated administrator path,
not an untrusted replacement source.

For format/identity verification without restoring, decrypt on the Mac and send
only the plaintext payload over SSH to a private file on the Pi. The identity
key remains on the Mac. The commands below use Bash with pipeline failure checking:

```bash
set -o pipefail
age --decrypt -i "$HOME/.config/platform-backup/identity.txt" recovery.age |
  ssh piotrek@192.168.68.227 'umask 077
cat > "$HOME/platform-recovery.tar"'
```

On the Pi, use the source installation ID from backup/status:

```bash
sudo platform-maintenance verify \
  --payload "$HOME/platform-recovery.tar" \
  --source-installation SOURCE_INSTALLATION_ID
rm -- "$HOME/platform-recovery.tar"
```

Verification checks all hashes, schema/shape, exact release/architecture/node
identity and safe component contents without changing the installation or
stopping writers. Database copies are inspected in private temporary staging.
The private received payload contains credentials: remove it after the command.
Verification and decryption alone do not prove restoration.

## 4. Restore to replacement storage

This step deliberately replaces the unused target installation. The original
source storage must be unavailable during final acceptance and must not run with
its restored identity. Use replacement SD/SSD storage on the same reference host,
install the exact same published platform/K3s release, and retain the original
hostname, interface/address/subnet, profile and dedicated-agent UID/GID layout.
Reserve the address before the rehearsal. Cross-host migration is not supported.

Container image caches are not part of this backup. The fresh installer imports
the same release's bundled platform/reference images. Additional app images must
remain available by the recorded digest from their registry, or be supplied from
separately retained OCI archives before resuming the app. Restored registry
credentials must still be valid. A data snapshot cannot recreate unavailable
application image bytes.

Leave the new target unused: no administrator, applications or additional PVCs.
Do not complete its browser setup. Record its new installation ID:

```bash
sudo platform-maintenance status
```

Transfer the decrypted payload from the off-device copy using step 3, then on
the replacement Pi use both the original source ID and the new target ID:

```bash
sudo platform-maintenance restore \
  --payload "$HOME/platform-recovery.tar" \
  --source-installation SOURCE_INSTALLATION_ID \
  --confirm-target FRESH_TARGET_INSTALLATION_ID
rm -- "$HOME/platform-recovery.tar"
```

Restore verifies the entire private staged copy before changing the target,
rechecks that the target remains unused after fencing, stops its writers and
replaces only the recorded host/K3s/volume roots. Imported image cache is retained;
fresh agent credentials are regenerated against the restored K3s identity.
Platform sessions are deleted before startup, so a fresh administrator login is
required. On versions with [machine tokens](machine-tokens.md), disaster
restore revokes all imported tokens and retains earlier revocation timestamps.
Issue new credentials after checking each client. Otherwise a credential revoked
after the backup could regain access. The restored administrator password and
Secrets belong to the backup's recovery point. Review later changes separately.
[In-place upgrade recovery](platform-upgrades.md) restores the fenced source
with its original session and token state.

The original management/app names, CA and access policies return. An already
trusted client should retain HTTPS trust. Reinstalling the same release is not
an upgrade path and does not substitute for this restore procedure.

## Interrupted commands

```bash
sudo platform-maintenance status
sudo platform-maintenance resume
```

A persistent journal and installer-owned systemd conditions block K3s/agent
startup during interrupted copying/replacement. The short condition check reads
the root-private journal as root; the network agent itself still runs under its
restricted dedicated account. A backup can resume normal
operation without overwriting source data. Restore resumes its verified private
staged payload; it does not request the off-device private key again. During
`resuming`, the complete files are already durable; only startup continues.

Before filesystem replacement begins (`fencing` or `quiescing`), an unwanted
restore can be cancelled using:

```bash
sudo platform-maintenance abort
```

After `restoring` begins, `abort` is refused; finish `resume`. Do not remove the
journal, startup conditions, fences or staging by hand to force startup. Installer
reruns refuse active maintenance. An external-command error intentionally omits
raw child diagnostics because they may contain credentials.

## Acceptance still required

Record release/asset identities, encrypted size, backup outage, restore start to
fresh verified login/app content, and actual errors. After a published restore:

1. With the original source disconnected, reopen the original trusted management
   URL on the Mac and refresh. The old session must no longer authorize management.
   Sign in with the administrator password from the recorded backup point. Setup
   and a new CA trust confirmation must not be required.
2. Open **Applications → recovery-demo**. Compare application/volume identity,
   **Storage details and history**, revision history and the original app URL.
3. Select **Open application**. The `before-backup` note/file must be present;
   `after-backup` must be absent. Download the original file and compare its
   `shasum -a 256 FILE` result with the value saved before backup.
4. In **Network**, compare the management/application source policies. Confirm
   normal trusted HTTPS for both platform and app. Check any configured Secret
   references without exposing values. A client on an allowed LAN can visit the
   app without a platform account, subject to normal per-device CA trust/discovery.
5. The native operator verification separately checks SQLite integrity, PVC/PV
   mapping, host/agent permissions, interruption/reboot behavior and exact dataset
   hashes. Browser completion alone does not fill these technical result fields.
6. Record Pass, Fail or Not run for each observation, the verified off-device copy,
   disconnected source, actual errors and measured restore-to-usable time.

Source coverage includes a real-K3s mutation-fence case and a Linux sandbox with
actual age, SQLite/file restoration and SIGKILL recovery. The sandbox models
service control, removes its source tree, creates an unused target at the same
logical paths and keeps ciphertext in a separate directory. It does not replace
physical media. Neither source test substitutes for systemd/reboot or
replacement-storage acceptance.
