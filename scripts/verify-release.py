# SPDX-License-Identifier: AGPL-3.0-only

"""Verify an offline Beepcorn release archive without running its images."""

import argparse
import hashlib
import io
import json
import tarfile
import tomllib
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

LICENSE = "AGPL-3.0-only"
EXPECTED_ARCHITECTURES = {"amd64": 62, "arm64": 183}


def _read_member(archive: tarfile.TarFile, name: str) -> bytes:
    for member in archive:
        if PurePosixPath(member.name).as_posix() == name and member.isfile():
            stream = archive.extractfile(member)
            if stream is not None:
                with stream:
                    return stream.read()
    raise ValueError(f"Missing archive member: {name}.")


def _read_json_blob(archive: tarfile.TarFile, descriptor: dict[str, Any]) -> Any:
    algorithm, digest = descriptor["digest"].split(":", 1)
    if algorithm != "sha256":
        raise ValueError("Unexpected OCI digest algorithm.")
    content = _read_member(archive, f"blobs/sha256/{digest}")
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError("OCI descriptor checksum mismatch.")
    return json.loads(content)


def _manifests(
    archive: tarfile.TarFile, index: dict[str, Any]
) -> Iterator[dict[str, Any]]:
    for descriptor in index["manifests"]:
        entry = _read_json_blob(archive, descriptor)
        if "manifests" in entry:
            yield from _manifests(archive, entry)
        else:
            yield entry


def _image_evidence(
    archive: tarfile.TarFile, manifest: dict[str, Any]
) -> tuple[bytes, int]:
    source = None
    machine = None
    for layer in reversed(manifest["layers"]):
        name = layer["digest"].replace(":", "/", 1)
        layer_stream = archive.extractfile(f"blobs/{name}")
        if layer_stream is None:
            raise ValueError(f"Missing OCI layer: {name}.")
        with layer_stream, tarfile.open(fileobj=layer_stream, mode="r|*") as entries:
            for member in entries:
                path = PurePosixPath(member.name)
                if not member.isfile():
                    continue
                if source is None and str(path) == "app/beepcorn-source.tar.gz":
                    content = entries.extractfile(member)
                    if content is None:
                        raise ValueError("Unreadable source archive layer entry.")
                    with content:
                        source = content.read()
                elif (
                    machine is None
                    and path.parent == PurePosixPath("app/packages/pydantic_core")
                    and path.suffix == ".so"
                ):
                    content = entries.extractfile(member)
                    if content is None:
                        raise ValueError("Unreadable native dependency layer entry.")
                    with content:
                        header = content.read(20)
                    if header[:6] != b"\x7fELF\x02\x01" or len(header) != 20:
                        raise ValueError("Invalid native dependency header.")
                    machine = int.from_bytes(header[18:20], "little")
        if source is not None and machine is not None:
            return source, machine
    raise ValueError("The image is missing its source archive or native dependency.")


def _verify_source(
    content: bytes, expected: dict[str, str], context: Path | None
) -> None:
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
        paths = {PurePosixPath(member.name) for member in archive if member.isfile()}
        required = {
            "Dockerfile",
            "LICENSE",
            "pyproject.toml",
            "uv.lock",
            "source-build.json",
            "frontend/package.json",
            "frontend/package-lock.json",
            "src/beepcorn/app.py",
            "scripts/verify-release.py",
        }
        missing = {name for name in required if PurePosixPath(name) not in paths}
        if missing:
            raise ValueError(
                f"Incomplete source archive: {', '.join(sorted(missing))}."
            )
        if context is not None:
            tracked = {
                p.relative_to(context) for p in context.rglob("*") if p.is_file()
            }
            if paths != tracked | {Path("source-build.json")}:
                raise ValueError(f"Source file list mismatch: {paths ^ tracked}")
            for path in tracked:
                if _read_member(archive, str(path)) != (context / path).read_bytes():
                    raise ValueError(f"Source content differs: {path}")
        metadata = json.loads(_read_member(archive, "source-build.json"))
        python_package = tomllib.loads(
            _read_member(archive, "pyproject.toml").decode()
        )["project"]
        web_package = json.loads(_read_member(archive, "frontend/package.json"))
        for package in (python_package, web_package):
            if (
                package["version"] != expected["version"]
                or package["license"] != LICENSE
            ):
                raise ValueError(
                    "The package version or licence differs from the release."
                )
        if metadata != expected:
            raise ValueError("The source metadata differs from the release.")
        if b"GNU AFFERO GENERAL PUBLIC LICENSE" not in _read_member(archive, "LICENSE"):
            raise ValueError("The complete Beepcorn licence is missing.")


def verify(
    oci: Path,
    *,
    revision: str,
    version: str,
    source_url: str,
    source_archive_url: str,
    context: Path | None = None,
    output: Path | None = None,
) -> str:
    expected_source = {
        "revision": revision,
        "version": version,
        "source_url": source_url,
        "source_archive_url": source_archive_url,
        "license": LICENSE,
    }
    expected_labels = {
        "org.opencontainers.image.revision": revision,
        "org.opencontainers.image.version": version,
        "org.opencontainers.image.source": source_url,
        "org.opencontainers.image.licenses": LICENSE,
        "io.beepcorn.source.archive": source_archive_url,
    }
    digests: dict[str, str] = {}
    with tarfile.open(oci, mode="r:") as archive:
        index = json.loads(_read_member(archive, "index.json"))
        for manifest in _manifests(archive, index):
            config = _read_json_blob(archive, manifest["config"])
            architecture = config["architecture"]
            if (
                config["os"] != "linux"
                or architecture not in EXPECTED_ARCHITECTURES
                or architecture in digests
            ):
                raise ValueError(f"Unexpected platform: {config['os']}/{architecture}.")
            labels = config["config"]["Labels"]
            if any(labels.get(key) != value for key, value in expected_labels.items()):
                raise ValueError(f"Release label mismatch on linux/{architecture}.")
            if config["config"]["User"] != "10001:10001":
                raise ValueError("The image must use the unprivileged runtime user.")
            source, machine = _image_evidence(archive, manifest)
            if machine != EXPECTED_ARCHITECTURES[architecture]:
                raise ValueError(
                    f"Native dependency has the wrong architecture for linux/{architecture}."
                )
            _verify_source(source, expected_source, context)
            digests[architecture] = hashlib.sha256(source).hexdigest()
    if set(digests) != EXPECTED_ARCHITECTURES.keys() or len(set(digests.values())) != 1:
        raise ValueError(
            "Expected both architectures with one matching source archive."
        )
    if output is not None:
        output.write_bytes(source)
    return digests["amd64"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("oci", type=Path)
    parser.add_argument("--context", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--source-archive-url", required=True)
    try:
        digest = verify(**vars(parser.parse_args()))
    except (KeyError, OSError, tarfile.TarError, ValueError) as error:
        parser.exit(1, f"Release verification failed: {error}\n")
    print(f"Verified linux/amd64 and linux/arm64. Source archive SHA-256 {digest}")


if __name__ == "__main__":
    main()
