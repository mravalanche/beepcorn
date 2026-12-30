#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail
revision=$GITHUB_SHA
if [[ "$GITHUB_EVENT_NAME" == workflow_dispatch ]]; then
  [[ "$RELEASE_TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
  revision=$(git rev-parse --verify "refs/tags/$RELEASE_TAG^{commit}")
  git merge-base --is-ancestor "$revision" origin/main
fi
context=$(mktemp -d)
out="$RUNNER_TEMP/verified"
mkdir "$out"
git archive "$revision" | tar -x -C "$context"
version=$(cd "$context" && python3 scripts/check-version.py ${RELEASE_TAG:+"$RELEASE_TAG"})
url="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY"
archive_url=""
if [[ "$GITHUB_REF" == refs/heads/main || -n "$RELEASE_TAG" ]]; then
  archive_url="$url/releases/download/v$version/beepcorn-source.tar.gz"
fi
trivy=aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36
# Report paths and rule IDs only, never matched credentials.
docker run --rm -v "$context:/src:ro" "$trivy" fs --scanners secret --format json /src |
  jq -e '[.Results[]? | .Target as $file | .Secrets[]? | [$file,.RuleID]] | ., (length == 0)'

oci="$out/image.tar"
# GHCR reads the multi-platform description from the index, not the individual images.
description="Download the corresponding source without signing in at /source on your Beepcorn instance. For releases, see $url/releases."
docker buildx build "$context" --platform linux/amd64,linux/arm64 \
  --annotation "index:org.opencontainers.image.description=$description" \
  --provenance=false --sbom=false --output "type=oci,dest=$oci" \
  --build-arg BEEPCORN_REVISION="$revision" --build-arg BEEPCORN_VERSION="$version" \
  --build-arg BEEPCORN_SOURCE_URL="$url" --build-arg BEEPCORN_SOURCE_ARCHIVE_URL="$archive_url"
python3 scripts/verify-release.py "$oci" --revision "$revision" --version "$version" \
  --source-url "$url" --source-archive-url "$archive_url" --context "$context" \
  --output "$out/beepcorn-source.tar.gz"

for arch in amd64 arm64; do
  image="beepcorn:ci-$arch"
  skopeo --override-arch "$arch" copy "oci-archive:$oci" "docker-archive:$RUNNER_TEMP/runtime.tar:$image"
  docker run --rm -v "$RUNNER_TEMP/runtime.tar:/runtime.tar:ro" -v beepcorn-db:/root/.cache/trivy \
    "$trivy" image --input /runtime.tar --scanners vuln --pkg-types os \
    --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 --no-progress
  docker load -i "$RUNNER_TEMP/runtime.tar"
  DOCKER_DEFAULT_PLATFORM="linux/$arch" bash scripts/smoke-image.sh "$image"
  rm "$RUNNER_TEMP/runtime.tar"
done

cd "$out"
sha256sum beepcorn-source.tar.gz > SHA256SUMS
skopeo inspect --raw "oci-archive:$oci" > "$RUNNER_TEMP/index.json"
jq -e --arg description "$description" '.annotations["org.opencontainers.image.description"] == $description' "$RUNNER_TEMP/index.json"
{
  echo "revision $revision"
  echo "index sha256:$(sha256sum "$RUNNER_TEMP/index.json" | cut -d' ' -f1)"
  jq -r '.manifests[] | "linux/\(.platform.architecture) \(.digest)"' "$RUNNER_TEMP/index.json"
} > image-digests.txt
sha256sum image.tar SHA256SUMS image-digests.txt > verified.sha256
echo "checksum=$(sha256sum verified.sha256 | cut -d' ' -f1)" >> "$GITHUB_OUTPUT"
cat image-digests.txt SHA256SUMS | tee -a "$GITHUB_STEP_SUMMARY"
