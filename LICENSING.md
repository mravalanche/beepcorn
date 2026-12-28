# Beepcorn licensing and release checks

## Software

The selected SPDX identifier is `AGPL-3.0-only`. Use this exact expression in Python and JavaScript package metadata, new first-party source headers where supported and the OCI label `org.opencontainers.image.licenses`. Keep the complete [licence](LICENSE) unchanged. Preserve attribution and copyright notices. Mark modified versions with relevant changes and dates. Accept software contributions under the same licence.

## Release implementation

These are Beepcorn project conventions for meeting the licence obligations. Consult sections 4–6 and 13 of LICENSE for the terms.

1. Build from a recorded revision. Stage the corresponding source of that exact build, including local modifications, preferred editable sources, lockfiles, interface definitions, migrations and scripts needed to build, install and run it. Include required dependency sources and notices as applicable. Review dependencies, fonts, artwork and the container base separately. Exclude secrets, user data and private mock-ups. Never substitute a moving default branch for versioned source.
2. Package the source archive with the image and expose it at a fixed public route. Show a prominent “Source code” download in the application shell and sign-in view, at no charge and without requiring a separate account. Make the licence and notices available too. Use a fixed allowlisted file path, never serve the working tree. Modified network deployments should rebuild the archive to include their changes.
3. Publish the matching archive alongside the release and give clear download instructions directly in the GHCR package description. Include the immutable revision, source URL and licence in OCI metadata. Keep source available alongside distributed versions.
4. In CI verify both architectures point to matching source, validate the archive against a clean build, and test unauthenticated downloads with authentication enabled. Verify the archive excludes credentials and runtime data. Record the release digest and source checksum.

## Scope

Third-party components retain their own notices and applicable terms. User-supplied posters and media are not relicensed. The reference boards are internal planning material. No separate documentation licence or logo usage policy is adopted in this handoff. Review those before distributing standalone brand or documentation assets. Do not impose additional restrictions on the covered software.

## Release dry run

The [Release dry run workflow](.github/workflows/release-dry-run.yml) takes
an existing `vMAJOR.MINOR.PATCH` tag. Use a tag whose version matches the
Python and frontend manifests. The workflow builds a local OCI archive
from the tagged Git archive for Linux amd64 and arm64. It verifies both
platforms, labels and corresponding source. It uses a read-only token and
keeps the OCI archive on the runner.
