# Registry bootstrap quota failure and correction

Recorded: 2026-12-15. [Release run 49397565020](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/49397565020),
[failed E2E job](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/49397565020/job/152040321592),
source `b2d47ecede4e9f2575e6b21adc613d73333b8275`, requested v0.2.3.
[Machine-readable evidence](2026-12-15-registry-bootstrap.json).

## Observed failure

Verification and both native bundle builds passed. E2E failed during
`platform.sh up --no-ui`: k3d's implicit `docker.io/library/registry:2` pull was
rejected by Docker Hub's anonymous pull quota. No test case started and no JUnit
file was produced. The strict acceptance summary failed and publication was
skipped; neither a v0.2.3 tag nor a release/draft existed when checked.

Artifact `16813066091` independently matched SHA-256
`25ad04717e2b1e001e2b5355b5aebc03c0174b7739068dbde1d8840ac3d4bba0`.
Its [retained bootstrap log](2026-12-15-registry-bootstrap/failed-bootstrap.log.gz)
records the rate-limit error and failed cleanup of a registry that was never
created. This is a dependency-bootstrap failure, not a failed application test.

## Correction and focused evidence

`dev/versions.env` now pins the registry to Docker's
[verified public ECR repository](https://gallery.ecr.aws/docker/library/registry):

```text
public.ecr.aws/docker/library/registry:2.8.3@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373
```

The ECR and Docker Hub `2.8.3` manifest responses were byte-identical and matched
that digest. The [retained index](2026-12-15-registry-bootstrap/registry-index.json)
contains native AMD64 and ARM64 descriptors. Both local registry launchers pass
the pin explicitly through k3d's `--image` option. Existing owned registries are
reused; foreign containers and creation failures retain their previous refusal
behavior. Full E2E checks the actual fresh container image against the pin.

Five added regressions execute the canonical launcher and historical baseline
creation path to check the selected image, binding, reuse, refusal and failure
propagation. All **187 Python regressions**, shell syntax and OpenAPI validation
pass locally. The real local ARM64 smoke check created an isolated k3d registry
from the pinned ECR image, verified loopback-only binding, HTTP `/v2/` status 200
and binary version 2.8.3, then deleted only that test registry. The
[smoke record](2026-12-15-registry-bootstrap/arm64-smoke.json) is retained.

The correction applies to this test-registry dependency. Other build and K3s
dependencies retain their existing image sources. The Pi, native installer,
platform data and public/private routing are unchanged. Strict non-empty,
zero-failure/zero-skip E2E acceptance remains enforced.

## Source CI result

The [full corrected-source run](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/49493383791)
passed at `ddb3959c9816c7acf1591c197cc6bc4216d1028a`: **39 cases, zero
failures/errors/skips**, with 45 step messages. The first registry observation
confirms the actual fresh container uses the configured ECR manifest. The real
bundle workflow uses AMD64 and development version `0.1.2`; this is not a
published v0.2.3 release. All five fast CI checks pass on the same implementation.

The independently verified source artifact identity/digest and check URLs are
recorded in the machine-readable result. [JUnit](2026-12-15-registry-bootstrap/source-junit.xml)
and [step messages](2026-12-15-registry-bootstrap/source-step-messages.json.gz)
are retained with hashes. Subsequent documentation/evidence changes preserve
the tested implementation and test-code trees.

## Publication retry

At the failed attempt, v0.2.3 had no tag or draft and was available for a new
**Release → Run workflow** from corrected `main`. **Re-run failed jobs** keeps
the previous prepared commit and does not select a later source fix.

The subsequent administrator dispatch succeeded in
[run 49514003222](https://github.com/piotrek1459/k8s-internal-platform/actions/runs/49514003222)
and published v0.2.3. Its [asset and native read-only assessment report](2026-12-15-v0.2.3-upgrade-assessment.md)
accepts A1 in [issue #44](https://github.com/piotrek1459/k8s-internal-platform/issues/44).
The version is now occupied. This resolution does not change the failed attempt
or count its absent tests as executed.
