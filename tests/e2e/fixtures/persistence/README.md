# SQLite and uploaded-file reference application

This non-root fixture supports M5 data-preservation acceptance. Native release
bundles include `persistence-v1` and `persistence-v2`; the local platform command
also builds/publishes them. The broker fast check runs its unit tests on every PR.
It is a bounded private reference workload, separate from the final application.

`DATA_DIR` defaults to `/data`. One persistent mount stores `notes.db`, its SQLite
WAL files and `uploads/`. The container requires no writable root filesystem or
service-account credential. SIGTERM drains HTTP before closing SQLite.

| Route | Behavior |
| --- | --- |
| `GET /` | Note/upload forms and download links. |
| `GET /healthz` | Database reachability; `UNHEALTHY=true` deliberately refuses readiness. |
| `POST /records` | JSON `text`, limited to 4,096 bytes, using a parameterized insert. |
| `PUT /files/{name}` | Bounded 1 MiB atomic upload, restricted filename, incomplete-upload cleanup. |
| `GET /files/{name}` | Actual file download. |
| `GET /state` | Build version, SQLite integrity, ordered rows and file SHA-256 hashes. |

The two images use the same storage schema so code rollback can be tested without
pretending to reverse data. Unit tests reopen the same directory and verify
records/download bytes; an oversized upload cannot overwrite an existing file.
E2E adds real PVC identity, lifecycle, unhealthy restoration, broker replacement
and external process-crash barriers. Physical reboot and replacement-storage
recovery retain separate acceptance gates.
