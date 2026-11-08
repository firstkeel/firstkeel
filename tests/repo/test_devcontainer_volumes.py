"""
Guards a promise made in .devcontainer/Dockerfile's comments.

The devcontainer runs as dev, not root, and a new volume takes its owner from
the image's directory at its mount point. The Dockerfile creates those
directories owned by dev; a volume added to docker-compose.yml without one
there mounts owned by root, and dev can't write to it.
"""

import re

import yaml

from tests.paths import ROOT

DEVCONTAINER = ROOT / ".devcontainer"


def _volume_targets() -> set[str]:
    """Container paths of the volumes - named or anonymous, not bind mounts."""
    compose = yaml.safe_load((DEVCONTAINER / "docker-compose.yml").read_text())
    targets = set()
    for service in compose["services"].values():
        for volume in service.get("volumes", []):
            source, _, target = volume.rpartition(":")
            # A bind mount's source is a host path: relative, absolute or
            # from .env.
            if not source.startswith((".", "/", "$")):
                targets.add(target or source)
    return targets


def _mount_points() -> set[str]:
    """The directories the Dockerfile's `install --directory ...` creates."""
    dockerfile = (DEVCONTAINER / "Dockerfile").read_text()
    match = re.search(
        r"^RUN install --directory [^\n]*\\\n((?:\s+\S+ \\\n)*\s+\S+)$",
        dockerfile,
        re.MULTILINE,
    )
    assert match is not None, "no `RUN install --directory ...` in the Dockerfile"
    return set(match.group(1).replace("\\", " ").split())


def test_every_volume_has_a_mount_point_owned_by_dev() -> None:
    targets, mount_points = _volume_targets(), _mount_points()
    assert targets == mount_points, (
        "docker-compose.yml's volumes and the directories the Dockerfile creates "
        f"for them differ - only in compose: {sorted(targets - mount_points)}, "
        f"only in the Dockerfile: {sorted(mount_points - targets)}"
    )
