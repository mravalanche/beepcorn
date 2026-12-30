#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail
test "$GITHUB_EVENT_NAME" = push
test "$GITHUB_REPOSITORY" = mravalanche/beepcorn
bash scripts/verify-download.sh
cd "$RUNNER_TEMP/verified"
image=ghcr.io/mravalanche/beepcorn
digest=$(awk '$1=="index" {print $2}' image-digests.txt)
[[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]
tags=("dev-$GITHUB_SHA")
if [[ "$GITHUB_REF" == refs/heads/main ]]; then
  version=${RELEASE_TAG#v}
  tags=("$version" "${version%.*}" "${version%%.*}" latest)
fi
printf '%s' "$GH_TOKEN" | skopeo login --username "$GITHUB_ACTOR" --password-stdin ghcr.io
for tag in "${tags[@]}"; do
  target="docker://$image:$tag"
  if [[ "$tag" == "${tags[0]}" ]]; then
    if skopeo inspect --raw "$target" > current.json 2> lookup.log; then
      echo "${digest#sha256:}  current.json" | sha256sum -c -
      continue
    fi
    grep -Eqi 'manifest unknown|name unknown|manifest_unknown|name_unknown' lookup.log || {
      cat lookup.log >&2
      exit 1
    }
  fi
  skopeo copy --all --preserve-digests "oci-archive:$PWD/image.tar" "$target"
  skopeo inspect --raw "$target" | sha256sum | grep -F "${digest#sha256:} "
  echo "$image:$tag@$digest" >> "$GITHUB_STEP_SUMMARY"
done
