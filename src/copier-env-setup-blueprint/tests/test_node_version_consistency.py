"""
Guards a promise made in .devcontainer/Dockerfile's comments.

The pinned Node base image's major version must match `engines.node` in each
npm manifest - package.json, which CI's setup-node reads, and with a coding
harness .devcontainer/agents/package.json - so the devcontainer and CI run
the npm tools on the same Node major.
"""

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent
MANIFESTS = [
    path
    for path in (
        REPO_ROOT / "package.json",
        REPO_ROOT / ".devcontainer" / "agents" / "package.json",
    )
    if path.is_file()
]


@pytest.mark.parametrize(
    "manifest", MANIFESTS, ids=lambda path: str(path.relative_to(REPO_ROOT))
)
def test_node_major_version_matches_dockerfile(manifest: Path) -> None:
    package_json = json.loads(manifest.read_text())
    engines_major = package_json["engines"]["node"].split(".")[0]

    dockerfile = (REPO_ROOT / ".devcontainer" / "Dockerfile").read_text()
    if re.search(r"^FROM node:slim AS node$", dockerfile, re.MULTILINE):
        pytest.skip("node base image floats on node:slim; no major to compare")
    match = re.search(r"FROM node:(\d+)-slim(?:@sha256:\w+)? AS node", dockerfile)
    assert match is not None, "couldn't find the node base image in the Dockerfile"

    assert match.group(1) == engines_major
