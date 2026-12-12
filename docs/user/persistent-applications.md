# Persistent applications — M5 increment A

Status: published v0.1.16 passed automated Pi validation. The administrator
reported successful manual acceptance on 2026-12-09; the A scenario is preserved.
Retained-volume management is published in v0.1.17 and passed automated Pi
validation; administrator B manual acceptance was reported on 2026-12-12. See the [volume guide](volumes.md). The
[publication record](../../tests/experiments/2026-12-08-v0.1.16-publication.md)
verifies release CI/assets. The
[native record](../../tests/experiments/2026-12-08-v0.1.16-native.md)
records actual data retention, guarded recovery, same-version rerun and reboot.
v0.1.15 predates application storage. Cross-version updates remain unsupported;
validation uses an isolated fresh installation or an explicitly approved test reset.
The [M5 tracker](https://github.com/piotrek1459/k8s-internal-platform/issues/31)
records the accepted A criteria and remaining B/C results.

The [release-specific manual walkthrough](../../tests/manual/m5-persistence.md)
provides the reference Pi URL, exact bundled image references and click-by-click
acceptance steps. Record actual results separately.

## Obtain the reference images

For a native installation, open the GitHub release corresponding to the installed
platform and download its `release.json` asset. On the reference Pi, copy
`targets.arm64.images["persistence-v1"]`; also retain the `persistence-v2` value
for the update step. AMD64 installations use `targets.amd64`. These are exact
digest references to images already imported by the installer; no registry
account, Docker installation or manual image import is required on the Pi.

For local development, the existing unified command builds and publishes the
reference images with the platform:

```bash
./scripts/platform.sh up
./scripts/platform.sh image persistence-v1
./scripts/platform.sh image persistence-v2
```

The two `image` commands print the references to paste into the wizard.

## Browser walkthrough

1. Open the installed platform URL and sign in. For home HTTPS, complete the
   normal per-device CA trust and browser Local Network prerequisites described
   in the [installation guide](../installation.md).
2. Select **New application**. Paste the `persistence-v1` digest reference and
   select **Next**. Registry preview is optional for pinned references; bundled
   images are already imported into the node and require no registry lookup.
3. Use a unique name, port `8080`, and readiness path `/healthz`. Select the
   permitted **Local network** access option. Home profiles allocate its address.
4. On **Configuration**, enable **Persistent storage**, set requested size `1Gi`
   and mount path `/data`. The reference application already writes its SQLite
   database and uploads there. Other images must be configured to use their mount.
5. Review and select **Deploy**. Wait for the accepted operation to succeed. Open
   the application details and record its volume ID and the displayed app URL.
6. Open that app URL. Enter a note and select **Save note**. Choose a small file,
   select **Upload file**, then use its download link to verify its content.
7. Return to the platform, select **Update**, change the image to the
   `persistence-v2` reference and select **Apply update**. After success, reopen
   the same app URL. Its version changes; the note and downloaded file remain.
8. Use **Restart**, then **Update → Replicas: 0** to stop and **Replicas: 1** to
   start. Recheck the note/file after each supported action. A persistent app
   rejects replicas above one. Updates deliberately have downtime.
9. For an explicitly scheduled native acceptance run, reboot the test Pi using
   the [operator checklist](../../tests/manual/native-acceptance.md), then verify
   normal HTTPS access, original volume identity and retained note/file content.
   A source-cluster pass alone does not establish this reboot result.
10. Select **Delete** on the application and confirm. Its workload/routes are
    removed; its PVC, metadata and deployment history remain. Published v0.1.17
    adds a [retained-volume screen](volumes.md), explicit reuse and separately
    confirmed volume erasure. Those actions are unavailable in v0.1.16; no manual
    PVC deletion is part of this flow.

The reference app's `/state` response additionally reports SQLite integrity,
records and SHA-256 file hashes. Automated acceptance checks these fields and
the actual downloaded bytes rather than relying on Pod readiness alone.

## API contract

Create requests use the same authentication, mutation header, idempotency key and
operation polling as the [API walkthrough](api-reference.md), with this extra field:

```json
{"storage": {"size": "1Gi", "mountPath": "/data"}}
```

Omitting storage or submitting null preserves stateless behavior. Claim names,
UIDs and host paths cannot be supplied by clients. Published v0.1.16 returns 422 for `existingVolumeId`
until B. Changing/removing storage through PATCH is refused; all supported
revisions reuse the server-assigned volume. `GET /apps/{id}` includes `storage`
with volume/claim identity, mount, requested size, last recorded state and
observation time. Revision history includes the requested storage identity.
No volume erasure or backup endpoint is introduced in A.

## Data and operational limits

One app has one local-path PVC and one mount, with zero or one running instance.
The chart uses `Recreate`; the worker waits for previous consumers and their
controllers to stop before applying another writer. The non-root container and
read-only root filesystem remain enforced. The separate `/tmp` volume is temporary.

Requested size is not a hard local-path disk quota. All volumes share host
storage. Application deletion retains its PVC, but deleting the PVC/namespace or
uninstalling K3s can remove its data under the provisioner's reclaim policy.
Retention across Pod replacement and code rollback do not provide recovery from
storage failure. Database migrations and file writes are not reversed by image
rollback. The [C host maintenance command](backup-restore.md) coordinates encrypted
backup/restore in source. Published native and replacement-storage recovery remain
pending; M5 stays open until those criteria are accepted.

The initial reference is SQLite plus uploads in one HTTP container. Multiple
applications receive independent volumes/databases. A separate PostgreSQL/MySQL
service, private TCP dependency profile and database-specific backup are outside
this increment.
