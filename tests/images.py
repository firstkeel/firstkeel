"""
Copy one file out of a pinned image, straight from its registry - no Docker.

For the online tests that run a tool at exactly the version a pin or the
Dockerfile names: the collector the labs run, kustomize and kubeconform. Each
file is cached under .cache/images/<digest>/, so a rerun downloads nothing.
"""

import io
import json
import os
import platform
import re
import tarfile
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from tests.paths import ROOT

CACHE = ROOT / ".cache/images"
TIMEOUT_SECONDS = 60
# An index first: a multi-arch image's digest names its index.
_ACCEPT = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)
_REFERENCE = re.compile(
    r"(?P<name>[^:@]+(?::\d+/[^:@]+)?)(?::[^@]+)?@(?P<digest>sha256:[0-9a-f]{64})"
)
_CHALLENGE = re.compile(r'(\w+)="([^"]*)"')
_ARCHITECTURES = {
    "x86_64": "amd64",
    "amd64": "amd64",
    "aarch64": "arm64",
    "arm64": "arm64",
}


class ImageFileError(RuntimeError):
    """The registry or the image doesn't hold what was asked for."""


def _split(name: str) -> tuple[str, str]:
    # Docker's rule: the first part is a registry if it looks like a host.
    first, _, rest = name.partition("/")
    if rest and ("." in first or ":" in first or first == "localhost"):
        return first, rest
    return "registry-1.docker.io", name if rest else f"library/{name}"


class _Registry:
    def __init__(self, host: str, repository: str) -> None:
        self.host = host
        self.repository = repository
        self.token: str | None = None

    def get(self, path: str, accept: str) -> bytes:
        url = f"https://{self.host}/v2/{self.repository}/{path}"
        headers = {"Accept": accept}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            with urlopen(Request(url, headers=headers), timeout=TIMEOUT_SECONDS) as r:
                return bytes(r.read())
        except HTTPError as error:
            challenge = error.headers.get("WWW-Authenticate", "")
            error.close()
            if error.code != 401 or self.token is not None:
                raise ImageFileError(f"{url}: HTTP {error.code}") from error
            self.token = self._anonymous_token(challenge)
            return self.get(path, accept)

    @staticmethod
    def _anonymous_token(challenge: str) -> str:
        scheme, _, params = challenge.partition(" ")
        fields = dict(_CHALLENGE.findall(params))
        if scheme.lower() != "bearer" or not fields.get("realm", "").startswith(
            "https://"
        ):
            raise ImageFileError(f"unsupported auth challenge: {challenge!r}")
        query = urlencode({k: v for k, v in fields.items() if k != "realm"})
        with urlopen(f"{fields['realm']}?{query}", timeout=TIMEOUT_SECONDS) as r:
            body: dict[str, Any] = json.load(r)
        token = body.get("token") or body.get("access_token")
        if not isinstance(token, str):
            raise ImageFileError(f"{fields['realm']} gave no token")
        return token

    def manifest(self, digest: str) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.get(f"manifests/{digest}", _ACCEPT))
        return found


def _platform_manifest(registry: _Registry, digest: str) -> dict[str, Any]:
    manifest = registry.manifest(digest)
    if "manifests" not in manifest:
        return manifest
    architecture = _ARCHITECTURES.get(platform.machine().lower(), "amd64")
    for entry in manifest["manifests"]:
        wanted = entry.get("platform", {})
        if wanted.get("os") == "linux" and wanted.get("architecture") == architecture:
            return registry.manifest(entry["digest"])
    raise ImageFileError(f"{digest} has no linux/{architecture} image")


def image_file(reference: str, path: str) -> Path:
    """
    Copy an executable out of an image pinned by digest, once.

    Args:
        reference: `name[:tag]@sha256:<digest>`, as pins and FROM lines hold it.
        path: The file's absolute path inside the image.

    Returns:
        Path: The cached copy, executable.

    Raises:
        ImageFileError: If the reference has no digest, the registry refuses,
            or no layer holds the file.
    """
    match = _REFERENCE.fullmatch(reference)
    if match is None:
        raise ImageFileError(f"{reference!r} is pinned by no digest")
    target = CACHE / match["digest"].removeprefix("sha256:") / Path(path).name
    if target.is_file():
        return target
    registry = _Registry(*_split(match["name"]))
    wanted = path.lstrip("/")
    # The newest layer that holds it wins, as in the image itself.
    for layer in reversed(_platform_manifest(registry, match["digest"])["layers"]):
        blob = registry.get(f"blobs/{layer['digest']}", "*/*")
        with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
            for member in archive.getmembers():
                if member.isfile() and member.name.removeprefix("./") == wanted:
                    source = archive.extractfile(member)
                    if source is None:
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # Per process: parallel workers may fetch the same file,
                    # and the last rename wins with identical bytes.
                    partial = target.with_name(f"{target.name}.{os.getpid()}")
                    partial.write_bytes(source.read())
                    # A binary to run.
                    partial.chmod(0o755)
                    partial.replace(target)
                    return target
    raise ImageFileError(f"no layer of {reference} holds {path}")
