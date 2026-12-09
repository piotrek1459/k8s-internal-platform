# Manual M5 A walkthrough — SQLite and uploaded files

Reference release: [v0.1.16](https://github.com/piotrek1459/k8s-internal-platform/releases/tag/v0.1.16).
This is a manual functional check. It does not measure human productivity.
Record the actual outcomes; this document does not claim that they passed.

## Starting point

On the validation Mac, open **https://platform-kip-542b5d2999d4.local:8443/** and sign in.
The verified installation CA is “Platform 542b5d2999d4 CA”; another device
requires its own normal CA trust and local-network browser permission.
The installation's URL changes after a fresh reset, so other installations use
their own printed address. Existing browser sessions may have been signed out
after automated testing.

For this validation installation, the temporary administrator credentials are
provided in the private local file `.local/m5-native/ACCESS.md` (ignored by Git);
they are not published in the repository.
No SSH, kubectl, Docker or registry account is needed for the steps below.

## Image references

These ARM64 images are included in the release and imported by its installer.
Paste each exact reference, including its digest.

**Version 1**

```text
platform.local/persistence-demo@sha256:cefe154c65c96b108c0a27717299984d2f2c85dbcc090ee270c5569041a87d57
```

**Version 2**

```text
platform.local/persistence-demo@sha256:1345d61d22f3a0d44796faa6f1a7daa9c673593fe36f904e5c9b07b0c1da3b8c
```

For another release/architecture, download its `release.json` asset and use
`targets.arm64.images["persistence-v1"]` and `["persistence-v2"]` (or `amd64`).
An image preview is optional for these pinned references; select **Next →**
without **Inspect image**. Bundled images need no reachable external registry.

## Browser workflow

1. Select **New application**. Paste Version 1 and select **Next →**.
2. Enter a unique name, such as `manual-notes`. Keep port `8080` and set
   **Readiness path** to `/healthz`. Select **Next →**.
3. Keep **Local network** exposure. The platform allocates the address.
   Select **Next →**.
4. Enable **Persistent storage**. Set **Requested size** to `64Mi` and
   **Mount path** to `/data`. Read the single-instance/downtime and size-limit
   information, then select **Next →**.
5. Review the image/storage settings and select **Deploy**. Wait for operation
   state **succeeded**. Open the application's details.
6. Confirm the storage region shows the requested mount/size and a volume ID.
   Record the volume ID and the **Open application** address.
7. Select **Open application**. Enter a recognisable note and select **Save note**.
   Upload a small plain-text file containing a known sentence using **Upload file**.
   Download it and confirm its content. The page should show `persistence-v1`.
8. Return to platform details. Select **Update**, replace the image with Version 2
   and select **Apply update**. After success, reopen the same app address.
   Verify `persistence-v2`, the original note and the downloaded file content.
9. Add another note/file after the update. Select **Restart** in the platform.
   After success, verify both the original and new data. Repeat with **Reapply**
    and verify the same content.
10. Open **Update** and change **Replicas** to `0`, then apply. The app deliberately
    stops and its address cannot serve requests. Set replicas to `1` and apply.
    Verify the same address, volume ID, notes and file contents after it starts.
11. Confirm the replicas field limits persistent apps to one. Do not expect
    multi-instance scaling for a single writable SQLite volume.
12. If checking explicit **History → Rollback**, select the original Version 1
    revision. After success, the page version changes back; the notes and files,
    including the post-update writes, remain. This fixture uses one compatible
    schema. Image rollback does not generally reverse data or database migrations.
13. For the disposable test app, select **Delete** and confirm the retention
    message. Its workload/route is removed and history/data are retained.
    Volume reuse and explicit erasure are unavailable until M5 B; backup/restore
    is M5 C. No manual PVC deletion is part of this walkthrough.

The automated native report separately verifies a real host reboot and exact
SQLite integrity/row/file hashes. A repeat host reboot should be scheduled with
the administrator; it interrupts all apps on the single-node Pi.

## Record the result

Supply the release, browser/device, app name, successful step numbers and any
unexpected behaviour. Record actual errors rather than replacing them with
successful retries. A successful response/readiness badge alone does not prove
that a note or file survived.

M5 A can receive manual acceptance after this workflow. The overall milestone
remains open for retained-volume lifecycle and verified encrypted off-device
backup/restoration.
