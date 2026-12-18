# Manual releases

Release publication starts only through `workflow_dispatch`. The Release workflow
has no PR, branch-push or tag-push trigger. PR workflows run fast validation checks;
they do not create release tags, release bundles or GitHub Releases.

## Publish from a branch

The workflow definition must first be present on the default branch (`main`) for
GitHub to expose manual execution. After that, a release requires no version-bump
PR or pre-existing tag.

1. Open the repository's **Actions → Release → Run workflow**.
2. Keep **Use workflow from** set to `main` to use the installed workflow definition.
3. Set **branch** to the source branch to release; the default is `main`.
4. Enter an unused **version** in `vMAJOR.MINOR.PATCH` format. Published versions are reserved.
5. Leave **prerelease** unchecked for a normal release, or check it for a prerelease.
6. Select **Run workflow**. On success, the workflow creates the version tag at the
   tested commit and publishes the complete release.

The source branch's HEAD is resolved once during preparation. Every validation,
E2E, build and publication job uses that exact SHA. Later commits on the branch
do not change the release already in progress. Tags cannot substitute for a
source branch.

For GitHub CLI, set `VERSION` to an unused release version before dispatch.

```bash
gh workflow run release.yml --ref main -f branch=main -f version="${VERSION:?Set VERSION first}" -f prerelease=false
```

`--ref` selects the workflow definition; `branch` selects the application source.
GitHub's [manual workflow guide](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
describes the UI and required repository access.

## Validation and publication

The workflow performs the following sequence:

1. Validate the version and source branch. Reject a published release, an existing
   tag at another commit, or a draft belonging to another commit.
2. Run all fast regression checks through `tests/run.py unit`.
3. Run the real-cluster API/browser/bundle E2E suite and build ARM64/AMD64 bundles.
4. Assemble and validate installer assets, compatibility/source metadata and checksums.
5. Create the tag at the tested SHA, create a draft, upload all seven assets and
   publish the release. Failed tests/builds never reach tag creation or publication.

The release builders and the fresh-cluster bundle test use the same
`BUILDKIT_IMAGE` index digest from `dev/versions.env`. The Google registry
mirror serves the upstream multi-platform BuildKit image. When updating the
pin, compare the index digests from both registries and verify Linux ARM64
and AMD64 support. Other build inputs can still require Docker Hub.

A failed upload can leave an unpublished draft and its tested tag. Rerun the
original workflow to retry that same commit. If a tag or draft already binds the
version to that commit, a fresh dispatch from a different branch HEAD requires a
new version. A failure before publication that creates neither tag nor draft
leaves the version available for a new dispatch. Existing published releases are
refused.

If the source changed to fix a failure, start a new **Run workflow** from the
updated branch. **Re-run failed jobs** retains the original prepared source SHA.
For example, the failed v0.2.3 attempt in
[run 49397565020](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/49397565020)
stopped at E2E registry bootstrap before any test case and created no tag or draft.
A fresh dispatch from corrected `main` succeeded in
[run 49514003222](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/49514003222)
and published v0.2.3. That version is now occupied; subsequent publications require
a new version. [Published/native verification](../tests/experiments/2026-12-15-v0.2.3-upgrade-assessment.md)
records the accepted A1 assessment and its remaining upgrade boundary.

The disposable local test registry uses the digest-pinned Docker Official Image
from [Docker's public ECR repository](https://gallery.ecr.aws/docker/library/registry),
configured as `REGISTRY_IMAGE` in `dev/versions.env`. Both local launchers pass it
explicitly to k3d instead of using k3d's anonymous Docker Hub default. The native
platform installer needs no local test registry. Other build/cluster dependencies
still use their documented image sources and require network availability.

`release/version.txt` is the development/test fallback version. The form input
supplies the released broker version, packaged chart version/appVersion, E2E
version, metadata and downloaded installation examples. Changing that fallback
file is not a prerequisite for publication. Release notes describe current
capabilities and limitations in `release/NOTES.md`.

Normal releases are the default and are marked Latest. Selecting `prerelease`
applies the prerelease label and does not mark that version Latest. This choice
is also recorded in `release.json` as the boolean `preview` field. The selection
controls publication labels; feature and native-host acceptance remains recorded
in [implementation status](../docs/status.md).

## Artifacts

Each `platform-vVERSION-linux-ARCH.tar.gz` contains a platform chart, namespace
manifest, platform/demo OCI archives, and `release.env`/`release.json`. Packaging
validates architecture, checksums and version labels. Each bundle also includes
`persistence-v1.oci.tar` and `persistence-v2.oci.tar`, the non-root SQLite/upload
reference images. Their digest references are available as
`targets.<architecture>.images["persistence-v1"]` and `persistence-v2` in the
published release manifest, and as `PERSISTENCE_V1_IMAGE`/`PERSISTENCE_V2_IMAGE`
in the installed release metadata. Normalized OCI archives and
containerd's `--local` import retain the exact recorded native digest references.

Protocol-capable releases publish seven assets: both native bundles, `install.sh`,
`INSTALL.md`, `release.json`, `SHA256SUMS` and the self-contained `upgrade-verify.py`.
Earlier releases retain their original six assets. The downloaded guide uses the selected version
and links to documentation at its release tag. `release.json` records the source
SHA, component pins and per-architecture `upgradeCompatibility` fingerprints.
Those fingerprints are preliminary compatibility observations, not authorization
to execute an upgrade. See the [upgrade assessment](../docs/user/platform-upgrades.md). One final `SHA256SUMS` is assembled after both native
bundles are available and covers the bundles, installer, guide, metadata and
off-device verifier. Targets declare `upgradeProtocol: 1` for the explicit
transaction; the read-only assessment alone never executes replacement.
The [machine-token migration](../docs/user/platform-upgrades.md#supported-transaction-boundary)
accepts only the exact published v0.2.5 source and the pinned additive SQL.
The strict E2E gate includes browser issuance, scoped deployment, revocation
and migration failure recovery. Since v0.2.8, a disposable registry also
receives a newly built image. The test checks that v1 still serves after
publication. Once the operation succeeds, it compares the live version with
the source SHA. The job allows 75 minutes and requires a non-empty result with
zero failures, errors or skips.

The [v0.2.8 report](../tests/experiments/2026-12-17-v0.2.8-validation.md)
records all 43 passing cases. Platform publication requires no deployment
credential, private runner or access to the Pi. The separate [application
workflow](../examples/private-ci/README.md) belongs in a trusted private
repository and is inactive here.

The target broker also supplies the native contract/image-export commands used
by preparation. Their executable is extracted from the verified OCI image;
no separately downloaded binary or Docker installation is required on the host.

GitHub hosts the OCI bundles; GHCR credentials are not required. Initial K3s,
Helm and system-image downloads still require network access. The
[installation guide](../docs/installation.md) describes host requirements and
remaining native-host acceptance. Published versions are listed on the
[GitHub Releases page](https://github.com/piotrek1459/k8s-internal-platform/releases);
[implementation status](../docs/status.md) records current acceptance and availability.

A run retains the source commit resolved during preparation. After correcting a
failing check on the source branch, start a new **Run workflow** dispatch to use
the updated branch HEAD. **Re-run failed jobs** retains the earlier prepared
commit. Preparation checks version/tag conflicts again on each new dispatch.

The standalone installer embeds the reviewed `installer/home.py`,
`installer/maintenance.py`, `installer/monitoring.py`, the private profile
helpers `installer/monitoring_profile.py` and `installer/monitoring_setup.py`,
`installer/recovery.py`,
`installer/upgrade.py`, the
three `upgrade_transaction`/`upgrade_host`/`upgrade_payload` modules and
the reviewed `release/upgrade-baselines.json` before asset checksums are
calculated; no extra mutable helper download is required. Bundle metadata also
records `PLATFORM_COMMIT` for exact same-source recovery identity. Age is installed
from the supported OS repository; only its public recipient is needed for backup.
The [recovery guide](../docs/user/backup-restore.md) defines the maintenance boundary. The
home profile, protected setup, CA trust and network contract are described in
[installation](../docs/installation.md). Source-guide version placeholders render
to the dispatched release version. Profile publication does not itself establish
[native Pi/Mac acceptance](../tests/manual/native-acceptance.md).
