# Publish an image and deploy it privately

The [workflow template](workflow.yml) updates **one existing application** on
an ARM64 Pi. It belongs in a separate, trusted private application repository.
This public platform repository never schedules a job on the home network.

**Validation status.** The [v0.2.8 rehearsal](../../tests/experiments/2026-12-17-v0.2.8-validation.md)
verified the publisher and deployment client from a trusted workstation
against the v0.2.7 Pi using a temporary registry. The full GitHub Actions
template, GHCR permissions and dedicated private runner remain on the
[final checklist](../../tests/manual/final-validation.md).

```text
GitHub-hosted build  ── tests and pushes ──▶ GHCR
         │                                   ▲
         │ manifest digest                   │ authenticated pull
         ▼                                   │
Private Linux runner ── HTTPS ──▶ platform ──▶ K3s application
         └── polls the same operation until it finishes
```

A GitHub-hosted build has no route to the Pi's private management address.
The deployment job runs on a dedicated machine that can already reach that
address. It needs outbound access to GitHub. No router port forwarding, public
domain or public management endpoint is required. Publishing an image alone
leaves the running application unchanged.

## 1. Prepare the application repository

Use a private repository with a protected `main` branch, trusted contributors
and [GitHub environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).
Check plan support for private repositories before setup. Require review of
workflow and application changes. Keep untrusted workflows, including those
from pull requests, off the private runner. A job label selects a machine and
provides no access control. See GitHub's
[self-hosted runner security guidance](https://docs.github.com/en/actions/reference/security/secure-use#hardening-for-self-hosted-runners).

The example files are in the [v0.2.8 source tree](https://github.com/piotrek1459/k8s-internal-platform/tree/v0.2.8/examples/private-ci).
The Linux installer does not install a CI runner. From a reviewed platform
checkout, copy the example to a new application checkout. Replace `APP_REPO`
with its absolute path.

```bash
APP_REPO=/path/to/private-application
mkdir -p "$APP_REPO/.github/workflows" "$APP_REPO/examples/private-ci"
cp -R examples/http-demo "$APP_REPO/examples/"
cp examples/private-ci/publish.sh "$APP_REPO/examples/private-ci/"
cp examples/private-ci/workflow.yml "$APP_REPO/.github/workflows/deploy.yml"
```

Merge these files into protected `main`. Open **Actions → Publish and deploy
privately → Run workflow** on `main`. Leave **Deploy to the existing application
after publication** unchecked. The hosted job tests the Go demo, builds for
`linux/arm64` and pushes `ghcr.io/owner/repository:ci-<commit>` with that job's
`GITHUB_TOKEN`. Copy the full `ghcr.io/owner/repository@sha256:…` reference from
the run summary. The digest comes from
[Buildx build metadata](https://docs.docker.com/reference/cli/docker/buildx/build/#metadata-file).
A skipped publishing job means the repository or branch checks failed.

## 2. Create the initial application

1. On a platform with [machine tokens](../../docs/user/machine-tokens.md),
   sign in over trusted home HTTPS. For a private GHCR package, select
   **Registries → Add credential**. Use `ghcr.io`, a GitHub username with
   read access to that package and a separate classic token with
   [`read:packages`](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
   The platform needs pull access only.
2. Select **Applications → New application**. Paste the digest reference from
   step 1 and select the pull credential. Choose **Next**. The first successful
   image fixes the repository that a deployment token can update.
3. Enter `ci-demo`, port `8080` and readiness path `/readyz`. Select
   **Local network (automatic address)** for this demo. Leave storage,
   environment variables and Secrets empty. Review and select **Deploy**.
4. Wait for `succeeded` and select **Open application**. Save the original URL.
   At `/version` the `version` field must match the first workflow's commit SHA.
   A LAN application is accessible to permitted clients without a platform login.
   Use an isolated test application without sensitive data.

## 3. Prepare the private deployment job

Use a dedicated, unprivileged Linux runner with Python 3.10 or later. Restrict
runner access to the trusted application repository and, where supported, the
reviewed workflow. Do not register the runner on the Pi or grant the runner
account sudo, Docker socket or Kubernetes access. The administrator installs
the reviewed client on the runner before registration.

```bash
sudo install -d -o root -g root -m 0755 /opt/kip
sudo install -o root -g root -m 0755 examples/private-ci/deploy.py /opt/kip/deploy.py
```

Register the runner with labels `self-hosted`, `linux` and `kip-deploy`.
The job uses the preinstalled client without checking out application code.
Restrict the runner to the required destinations. For a home Pi, confirm that
the runner resolves the management name and its source is allowed under
**Network → Management networks**. A VPN also needs appropriate routing and
name resolution. Multicast `.local` discovery may be unavailable across a VPN.

In **Settings → Environments** create `private-deployment`. Allow deployments
only from `main` and configure reviewer approval where available. In the
platform select **Machine tokens → Create token**, choose `ci-demo`,
**Read status and deploy** and a short lifetime. Select **Generate token**.
Configure these values in the GitHub environment.

| Setting | Type | Value |
| --- | --- | --- |
| `KIP_TOKEN` | Environment secret | One-time machine token for `ci-demo`. Keep it separate from registry credentials. |
| `KIP_APP_ID` | Variable | Application ID from **Machine tokens**, such as `app_0123456789abcdef`. |
| `KIP_URL` | Variable | Management origin from **Network**, e.g. `https://platform-kip-ID.local:8443`. Omit the API path. |
| `KIP_CA_FILE` | Variable | Absolute runner path to the public CA certificate in PEM format, e.g. `/opt/kip/platform-ca.pem`. Omit when already trusted by Python. |

Obtain the public CA from **Connect this device** and compare its SHA-256
fingerprint with the trusted installation record before installing it on the
runner. Keep the CA private key on the server. With an already secured
[SSH-only forward](../../docs/reference/installation-v0.1.12.md#4-open-the-ui-over-ssh),
`http://127.0.0.1:8080` is also supported. The workflow never creates a tunnel.
`home-http` disables machine tokens. The client checks the connected address
before sending the token and refuses redirects, public peers and invalid TLS.

## 4. Deploy a change and verify it

1. Merge a reviewed change to the application. Dispatch the workflow again on
   `main`, this time checking **Deploy to the existing application after
   publication**. Approve the environment deployment if configured.
2. The private job reads the current application version and submits that
   version and the published digest. HTTP 202 confirms admission. Follow the
   printed operation ID until `succeeded`. A busy application, failed operation,
   `needs_attention` or timeout fails the job.
3. In **Applications → ci-demo → History**, match the successful revision's
   digest against the run summary and **Initiated by** against `machine:<token ID>`.
   Reopen the original `/version` URL. Its version must match the new commit.
4. For a rehearsal, revoke the token and verify that another deployment attempt
   fails with 401 without adding a revision. Remove the environment secret.
   Delete only the disposable app and its unused pull credential when finished.

A lost transport response allows up to three attempts with identical request
bytes and the same `github-<run ID>` key. A rerun may read a different application
version. Check history before retrying a timeout, interruption, 409 or 412.
Revocation cannot cancel already admitted work. The
[API guide](../../docs/user/machine-tokens.md) explains scope and recovery.

For [M7 AC08](https://github.com/piotrek1459/k8s-internal-platform/issues/44),
record the reviewed commit, platform release, publish and deployment job results,
digest, operation, machine actor, live version and denial after revocation.
Exclude credentials and private network details. The
[isolated K3s test](../../tests/e2e/private_ci.py) exercises the publisher and
client against a temporary registry. GitHub permissions, GHCR access and the
private runner route require their own deployment rehearsal.
