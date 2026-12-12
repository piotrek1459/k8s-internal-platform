# Native backup file-handling correction — source verification

Recorded: 2026-12-12. [PR #38](https://github.com/piotrek1459/k8s-internal-platform/pull/38)
corrects the [published v0.1.18 native refusal](2026-12-12-v0.1.18-native.md).
Actual native v0.1.18 backup remains failed; source results do not convert it to
an accepted backup or physical restore. AC09–12 and issue #31 remain open.

| Item | Verified identity/result |
| --- | --- |
| Implementation | `17babd80965fea084c8cdf2f7a2840c630971480` |
| Base release/source | v0.1.18, `6f5bc982616171b53a0cb87b7b1cf0f7087eb92b` |
| Full source E2E | [run 49017051294](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/49017051294); 38 unique cases, zero failures/errors/skips |
| Downloaded artifact | `16637985101`, SHA-256 `2a5fed50a50324bcd837aa9bbd8fac4b04e46e1cb1db3bc7c7aa6c32649c0278` |
| Sanitized steps | 43 |
| Fast regressions | 154 local Python cases; all five implementation PR checks passed |
| Source-built bundle | AMD64 development fixture 0.1.2; not a fixed published release |

The archive digest matches authenticated GitHub metadata. The
[machine record](2026-12-12-native-backup-fix-source.json) retains exact source,
runtime/test tree identities and exported hashes. Curated artifacts are
[JUnit](2026-12-12-native-backup-fix-source/junit.xml),
[compressed steps](2026-12-12-native-backup-fix-source/steps.json.gz) and
[status-only runtime](2026-12-12-native-backup-fix-source/broker-runtime.json).
No raw backup, key, credential, kubeconfig or private browser state is exported.
The later evidence/documentation commit changes no runtime or test-runner tree.

## Correction and evidence

Only the exact owned Kine Unix socket is excluded from preflight/snapshot walks.
Its reserved path cannot be restored as data, even from a hash-consistent archive.
Unknown special files, foreign ownership and aliases remain refused. Setgid/sticky
directories retain group-inheritance and mode bits; set-ID regular files and
setuid directories remain refused.

The expanded existing Linux recovery case uses a real Unix socket and kubelet-style
numeric groups 2000/65532 and setgid directories. It verifies actual age encryption,
wrong-key/corrupt/occupied-target refusal, SIGKILL/resume, original rows/files,
revoked sessions, excluded runtime IPC, retained directory modes and numeric
ownership, and reserved-runtime-path refusal before mutation. The same scenario
with unmodified published v0.1.18 helpers reproduced the socket failure locally.
Focused regressions, full OpenAPI and shell checks passed.

A separate source-only read-only walk accepted the actual Pi layout while hashes
confirmed that installed published helpers were unchanged. This check did not run
a corrected backup or restore on the Pi. The Linux sandbox models service control
and recreates a fresh target tree at the same logical paths after source removal;
its ciphertext directory is separate. Neither is native systemd/recovery or
physical replacement-media acceptance. All prior workflows and both fresh home
profiles/source-bundle deployment also passed in the full 38-case run.

## Remaining serial gates

Administrator review/merge and manual release precede validation of the fixed,
unmodified published assets. Native backup and interruption/recovery boot must
pass, an encrypted Mac copy must be independently verified, and physical restore
must succeed with original source storage unavailable. The prepared USB has not
been used as a restore target. Final browser/manual review and measured recovery
remain required before AC09–12 or M5 can be completed. Cross-version upgrades
remain refused; the earlier v0.1.18 failure and untested legacy-archive restoration
remain recorded separately.
