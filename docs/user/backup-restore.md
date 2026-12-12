# Coordinated backup and restore — M5 C

Status: implemented in the C source branch; published-release and physical
replacement-storage acceptance remain pending in
[issue #31](https://github.com/piotrek1459/k8s-internal-platform/issues/31).
Published v0.1.17 does not contain this command. These instructions require a
release containing C, installed on a dedicated single-node Linux host.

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
Internal file aliases are canonicalized; escaping links, directory links,
special files and set-ID files are refused. Foreign changes to the cluster or
host storage during maintenance are outside the supported ownership boundary.

K3s requires its original server token with the datastore; stopping its service
alone does not stop its containers. See the official
[SQLite backup/restore contract](https://docs.k3s.io/datastore/backup-restore)
and [stopping behavior](https://docs.k3s.io/upgrades/killall).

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
required. The restored administrator password/Secrets belong to the backup's
recovery point; review later credential revocations separately.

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

1. Sign in normally from the Mac over trusted LAN HTTPS; the old session must fail.
2. Verify history, Secret references, access policies, volume/PVC/PV mapping and
   host/agent permissions. No user operation may require manual path repair.
3. Verify SQLite integrity, original records and downloaded file hashes. Writes
   made after backup must be absent at the restored recovery point.
4. Verify the source is unavailable and the backup was independently copied off
   its primary storage. Retain the failed observations and measured recovery time.

Source coverage includes a real-K3s mutation-fence case and a Linux sandbox with
actual age, SQLite/file restoration and SIGKILL recovery. The sandbox models
service control and uses separate directories rather than physical media. Neither
source test substitutes for systemd/reboot or replacement-storage acceptance.
