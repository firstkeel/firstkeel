"""
Guards a promise made in .devcontainer/Dockerfile's comments.

The Dockerfile copies Node from a pinned node:<major> image, and engines.node
in each npm manifest - package.json, which CI's setup-node reads, and
.devcontainer/agents/package.json, the coding-agent CLIs' - names a major.
Nothing keeps them in sync automatically, so this asserts it - and that
Dependabot leaves the image's major alone (see .github/dependabot.yml), so a
major bump can't open a PR this test always fails.
"""

import json
import re

import pytest
import yaml

from tests.paths import ROOT

MANIFESTS = ["package.json", ".devcontainer/agents/package.json"]


@pytest.mark.parametrize("manifest", MANIFESTS)
def test_node_version_consistency(manifest: str) -> None:
    package_json = json.loads((ROOT / manifest).read_text())
    engines_major = package_json["engines"]["node"].split(".")[0]

    dockerfile = (ROOT / ".devcontainer" / "Dockerfile").read_text()
    match = re.search(r"^FROM node:(\d+)", dockerfile, re.MULTILINE)
    assert match is not None, "no `FROM node:<major>...` line in the Dockerfile"
    dockerfile_major = match.group(1)

    assert engines_major == dockerfile_major, (
        f"{manifest} engines.node ({engines_major}) does not match the "
        f"Node major version pinned in .devcontainer/Dockerfile ({dockerfile_major})"
    )


def test_dependabot_leaves_the_node_major_alone() -> None:
    dependabot = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text())
    [docker] = [
        update
        for update in dependabot["updates"]
        if update["package-ecosystem"] == "docker"
    ]
    assert {
        "dependency-name": "node",
        "update-types": ["version-update:semver-major"],
    } in docker["ignore"]
