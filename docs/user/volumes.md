# Retained volumes — M5 increment B

Status: published v0.1.17 passed [automated native validation](../../tests/experiments/2026-12-11-v0.1.17-native.md).
Administrator B manual acceptance was reported on 2026-12-12.
Published v0.1.16 supports new volumes and retention only. Its accepted
[A walkthrough](../../tests/manual/m5-persistence.md) remains unchanged.
These B operations are available from published v0.1.17.

## Browser operation

**Volumes** shows attached storage, detached retained data, deletion progress and
deleted history entries. Expand **Storage details and history** for recorded
claim/PV identity, observation time, version and application associations. This
is metadata; the platform does not browse application database rows or files.
The application's own UI/API remains responsible for reading its data.

Deleting an application removes its workload/routes and retains its volume.
Detachment completes only after Pod and controller references are absent. A
stopped application still owns its volume; replicas zero does not permit reuse.

To reuse data, select **Deploy with this volume**, supply a compatible image and
application settings, and continue to **Configuration**. **Persistent storage**,
**Reuse a retained volume** and the selected volume are prefilled. The original
size, class and mount are retained. The same choice is available directly in the
new-application wizard. Review and deploy normally. A concurrent attachment or
deletion is refused; failure does not allocate replacement storage or discard
the retained dataset. An old deleted application cannot regain the volume by
rolling back its historical revision.

To remove data, select **Delete data** on a detached volume. Type the exact volume
ID and select **Confirm deletion**. This destroys the database and uploaded files;
application and volume history remain. The UI shows `deleting` while finalizers
and local-path reclamation run. Success is `deleted`, after the recorded PVC and
PV have disappeared. This is logical reclamation, not forensic secure erasure.

`deletion_blocked` retains the reservation. Resolve the ownership/consumer/storage
conflict, refresh the details and select **Retry deletion**, confirming the ID
again. Reloading the browser or replacing the broker does not release a pending
deletion reservation. The broker never deletes host directories, removes unknown
finalizers or modifies PVs to force completion.

Only one writable instance is supported; updates have downtime. Requested size
is not an enforced filesystem quota. Reusing an image requires schema/data
compatibility. Neither reuse nor code rollback reverses a database migration.
The [C backup/restore guide](backup-restore.md) describes the implemented source
command. Published native and replacement-storage acceptance remain pending.

## API operation

All paths are authenticated management endpoints under `/api/v1`; mutations
require `X-Requested-With`. App creation retains its normal `Idempotency-Key`.

| Request | Result |
| --- | --- |
| `GET /volumes` | `{"items":[...]}` including active, retained, pending and deleted metadata. |
| `GET /volumes/{id}` | Volume version, state, current/former/history associations, recorded PVC/PV identity and deletion message. No host paths, intent nonce or file contents. |
| `POST /apps` with `"storage":{"existingVolumeId":"vol_...","mountPath":"/data"}` | Normal 202 app operation. Do not include a new `size`; compatible size/class/mount are retained and reserved atomically. |
| `DELETE /volumes/{id}` with `{"version":3,"confirmation":"vol_..."}` | 202 and `Location` pointing to the volume status; poll GET until `deleted` or `deletion_blocked`. |

Incorrect confirmation/shape returns 400, an attached/incompatible/reserved volume
returns 409, and a stale version returns 412. A deletion response lost after
acceptance can be replayed using its originally accepted version and exact ID;
completed replay returns 200 with the deletion tombstone. No separate
application operation or `Idempotency-Key` is fabricated for detached deletion.

Missing/replaced claim identity, foreign intent, uncertain consumers, unsupported
reclaim policy or unresolved finalizers never imply successful erasure. Only the
supported local-path Delete profile is reclaimed automatically. Native acceptance
verified the owned fixtures' backing-directory removal on the reference Pi; see
the linked native report. This does not establish backup or replacement-storage recovery.
