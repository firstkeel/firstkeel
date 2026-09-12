import json
import re
from pathlib import Path

# .devcontainer/Dockerfile copies the Node binary from a pinned node:<major>
# image, and package.json's engines.node documents that same contract for
# npm tooling. Nothing keeps the two in sync automatically, so this asserts
# it - see the Node stage comment in the Dockerfile and engines.node in
# package.json for how each is read.
REPO_ROOT = Path(__file__).resolve().parent.parent


def test_node_version_consistency() -> None:
    package_json = json.loads((REPO_ROOT / "package.json").read_text())
    engines_major = package_json["engines"]["node"].split(".")[0]

    dockerfile = (REPO_ROOT / ".devcontainer" / "Dockerfile").read_text()
    match = re.search(r"^FROM node:(\d+)", dockerfile, re.MULTILINE)
    assert match is not None, "no `FROM node:<major>...` line in the Dockerfile"
    dockerfile_major = match.group(1)

    assert engines_major == dockerfile_major, (
        f"package.json engines.node ({engines_major}) does not match the "
        f"Node major version pinned in .devcontainer/Dockerfile ({dockerfile_major})"
    )
