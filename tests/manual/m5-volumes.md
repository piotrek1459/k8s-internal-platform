# Manual M5 B walkthrough — retain, reuse and delete data

Status: administrator acceptance reported on 2026-12-12 for published v0.1.17.
See the [acceptance record](../experiments/2026-12-12-m5-b-manual-acceptance.md). Release CI,
asset verification and [automated native validation](../experiments/2026-12-11-v0.1.17-native.md) passed. Published
v0.1.16 does not provide these volume operations. The accepted
[M5 A scenario](m5-persistence.md) is preserved separately.

## Reference installation and images

The reference Pi uses published [v0.1.17](https://github.com/piotrek1459/k8s-internal-platform/releases/tag/v0.1.17)
and the home-HTTPS profile. Open
**https://platform-kip-9232c7e32bc4.local:8443/** from the Mac on the same permitted
LAN. A separate installation has its own printed hostname.

For a device without the new certificate trust, open
**http://192.168.68.227:8080/connect** and follow enrollment before sign-in.
The SSH/enrollment-verified CA SHA-256 for this reference installation is
`8F:DD:48:4F:1E:A5:7B:C0:77:71:17:A8:35:C4:1D:23:26:CE:52:CF:9C:8D:07:CB:43:AE:82:B0:B5:B0:B6:BF`.
The test administrator password is provided privately and is not included here.
macOS must also allow the browser under **Privacy & Security → Local Network**.

Copy the following exact ARM64 SQLite demo reference into **Image reference**:

```text
platform.local/persistence-demo@sha256:e77a4386494f5a063538950e51b9b6ae66a69e50e328044794773735edfe6cb2
```

The optional v2 reference for reuse or an update is:

```text
platform.local/persistence-demo@sha256:97abe997a7c2c961ef20784d6d8d5a0d458e3682e80072815d2d23096a568436
```

Both images were imported by the published installer. Select **Next →** directly;
registry inspection is unnecessary for these pinned references. `platform.local`
is an imported image name, not a registry service to open in the browser. Other
releases or AMD64 installations shall use their own `release.json` image entries.

## Browser scenario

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
and PVC/PV reclamation. Published v0.1.17 native validation also verified
the owned fixtures' backing-directory removal and unrelated-data preservation.
Browser completion alone does not establish a successful
backup or replacement-storage restoration; those remain increment C.
