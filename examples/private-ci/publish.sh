#!/usr/bin/env bash
# Publish the demo from the application checkout. Only a verified digest goes to stdout.
set -euo pipefail

repository="${1:?expected an image repository without a tag}"
platform="${2:?expected linux/arm64 or linux/amd64}"
[[ "$repository" =~ ^(ghcr\.io/[a-z0-9._-]+|localhost:[0-9]{1,5})/[a-z0-9._-]+$ ]] || exit 2
[[ "$platform" == linux/arm64 || "$platform" == linux/amd64 ]] || exit 2
commit="$(git rev-parse --verify HEAD)"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]] || exit 2
metadata="$(mktemp)"
trap 'rm -f -- "$metadata"' EXIT

docker buildx build --platform "$platform" --provenance=false --push \
    --build-arg "VERSION=$commit" --tag "$repository:ci-$commit" \
    --metadata-file "$metadata" examples/http-demo >&2
python3 - "$metadata" <<'PY'
import json, re, sys

with open(sys.argv[1]) as stream:
    digest = json.load(stream).get("containerimage.digest")
if not isinstance(digest, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
    raise SystemExit("Buildx did not return a manifest digest.")
print(digest)
PY
