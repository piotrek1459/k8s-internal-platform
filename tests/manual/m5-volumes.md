# Manual M5 B walkthrough — retain, reuse and delete data

Status: prepared for a release containing increment B. Published v0.1.16 does not
provide these volume operations. The exact release/image references and installed
platform address shall be recorded during the next published-asset Pi validation.
The accepted [M5 A scenario](m5-persistence.md) is preserved separately.

Use the platform's trusted HTTPS address, sign in, and use the exact bundled
SQLite demo image reference provided for that validated release. No SSH, kubectl,
Docker or registry account is required for normal application/volume actions.

1. Deploy a disposable SQLite demo with persistent storage at `/data`, size
   `64Mi`, port `8080`, readiness `/healthz`, and Local network access. For its
   bundled digest reference, select **Next →** without registry inspection.
2. Open the app. Save a recognisable note, upload a small file containing a known
   sentence, download it and verify its contents. Record the app's volume ID.
3. Open **Volumes**, find that ID and expand **Storage details and history**.
   Confirm the active app association and record the claim UID. Reuse and data
   deletion must be unavailable while it belongs to the app.
4. Stop the app through replicas `0`. Confirm the volume still belongs to it and
   remains unavailable for reuse/deletion. Restart at replicas `1` and verify
   the original note and file.
5. Delete the disposable app through its normal confirmation. Its route/workload
   disappears; **Volumes** shows the same volume as `retained`, detached, with
   its former association and original claim UID.
6. Select **Deploy with this volume**. Enter a compatible bundled demo image and
   a new unique app name. Continue to Configuration and verify **Reuse a retained
   volume**, the original volume ID, size and mount. Review and deploy.
7. Open the new app URL. Verify the original note and downloaded file content;
   add another note/file. Verify the same volume/claim identity in Volumes and
   both application associations in its history.
8. Delete the replacement app. Confirm that the volume returns to retained state
   with both old and newly written data retained. Optionally reuse it once more
   to check both datasets, then delete that disposable app again.
9. Select **Delete data** for this disposable volume. Read the destructive action
   message. Enter an incorrect ID and confirm that **Confirm deletion** remains
   disabled. Cancel; the retained volume must remain unchanged.
10. Request deletion again, type the exact ID and confirm. Observe `deleting`
    followed by `deleted`. The history entry remains; reuse is unavailable.
    No manual finalizer removal or PVC deletion belongs to this user scenario.
11. Confirm an unrelated app/volume remains available. Record release, device,
    browser, tested steps and actual outcomes, including any failed observations.

Automated source tests separately cover concurrent reservations,
failed first deployments, foreign ownership, finalizer waits, broker interruption
and PVC/PV reclamation. Published native validation must additionally verify
the owned fixture's backing-directory removal and unrelated-data preservation.
Browser completion alone does not establish a successful
backup or replacement-storage restoration; those remain increment C.
