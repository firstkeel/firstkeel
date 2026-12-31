"""Render the devcontainer and verify it runs as the non-root dev user."""

import json
import os
import re
from pathlib import Path

import pytest
import yaml

from firstkeel_kit.components.catalog import component_choices
from firstkeel_kit.components.model import DEV_USER
from tests.dockerfile import UV_MOUNT, stages, uv_copies
from tests.paths import ROOT, TEMPLATE
from tests.rendering import PROJECT_TYPES, Rendered

EVERYTHING = (
    f"harnesses={json.dumps(list(component_choices('harnesses').values()))}",
    'notebooks=["marimo"]',
    'web_automation=["crawlee", "playwright"]',
)
ANSWERS = [(), ("harnesses=[]",), EVERYTHING]


def workspace(project_dir: Path) -> dict[str, object]:
    compose = yaml.safe_load(
        (project_dir / ".devcontainer/docker-compose.yml").read_text()
    )
    service: dict[str, object] = compose["services"]["workspace"]
    return service


def volume_targets(project_dir: Path) -> set[str]:
    """The workspace's volumes - named or anonymous, not bind mounts."""
    volumes = workspace(project_dir)["volumes"]
    assert isinstance(volumes, list)
    targets = set()
    for volume in volumes:
        source, _, target = volume.rpartition(":")
        # A bind mount's source is a host path: relative, absolute or from .env.
        if not source.startswith((".", "/", "$")):
            targets.add(target or source)
    return targets


def mount_points(dockerfile: str) -> dict[str, set[str]]:
    """The directories each `install --directory` creates, by its options."""
    block = re.search(
        r"^RUN install --directory .*?(?=^\S|\Z)", dockerfile, re.DOTALL | re.MULTILINE
    )
    assert block is not None, "no `RUN install --directory ...` in the Dockerfile"
    created: dict[str, set[str]] = {}
    for command in re.split(r"&&|^RUN ", block.group(0), flags=re.MULTILINE):
        words = command.replace("\\", " ").split()
        if words[:2] == ["install", "--directory"]:
            options = " ".join(word for word in words[2:] if word.startswith("--"))
            created[options] = {word for word in words[2:] if word.startswith("/")}
    return created


@pytest.mark.parametrize("answers", ANSWERS, ids=["defaults", "bare", "everything"])
def test_every_volume_has_a_mount_point_the_dev_user_owns(
    rendered: Rendered, answers: tuple[str, ...]
) -> None:
    project_dir = rendered(*answers)
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    created = mount_points(dockerfile)
    workspace_dirs = created.pop(
        f"--owner={DEV_USER.name} --group=devtools --mode=2775"
    )
    home_dirs = created.pop("", set())
    assert not created
    assert workspace_dirs | home_dirs == volume_targets(project_dir)
    assert all(path.startswith("/workspace/") for path in workspace_dirs)
    assert all(path.startswith(f"{DEV_USER.home}/") for path in home_dirs)
    # A manual `npm install` for the harnesses stays off the host, and a
    # project without them gets no stray .devcontainer/agents/ mount point.
    assert ("/workspace/.devcontainer/agents/node_modules" in workspace_dirs) is (
        project_dir / ".devcontainer/agents/package.json"
    ).is_file()
    # The home's are created by root, parents included: handed over after.
    chown = f"&& chown -R {DEV_USER.name}:{DEV_USER.name} {DEV_USER.home}\n"
    assert (chown in dockerfile) is bool(home_dirs)


@pytest.mark.parametrize("answers", ANSWERS, ids=["defaults", "bare", "everything"])
def test_the_devcontainer_never_runs_as_root(
    rendered: Rendered, answers: tuple[str, ...]
) -> None:
    project_dir = rendered(*answers)
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    # The dev stage is the last one, and ends on the user - after every
    # install, so the devtools group covers what they put in /usr/local.
    dev_stage = dockerfile.split(" AS dev\n")[-1]
    assert "\nFROM " not in dev_stage
    assert dev_stage.rstrip().endswith(f"\nUSER {DEV_USER.uid}")
    assert dev_stage.count("\nUSER ") == 1
    assert "find /usr/local -type d -exec chgrp devtools {} +" in dev_stage
    assert (
        "\nRUN "
        not in dev_stage.split("&& find /usr/local")[1].split(
            "RUN install --directory"
        )[0]
    )

    devcontainer = (project_dir / ".devcontainer/devcontainer.json").read_text()
    assert f'"remoteUser": "{DEV_USER.name}",' in devcontainer
    assert '"updateRemoteUserUID": true,' in devcontainer

    service = workspace(project_dir)
    environment = service["environment"]
    assert isinstance(environment, dict)
    # Somewhere the dev user can write, outside the bind-mounted repository.
    assert environment["COVERAGE_FILE"] == "/tmp/.coverage"
    assert "no-new-privileges:true" in service["security_opt"]  # type: ignore[operator]
    compose = (project_dir / ".devcontainer/docker-compose.yml").read_text()
    assert "/root" not in compose

    agents = (project_dir / "AGENTS.md").read_text()
    assert f"You run as `{DEV_USER.name}`, not root" in agents
    readme = (project_dir / "README.md").read_text()
    assert f"The devcontainer runs as `{DEV_USER.name}`" in readme
    assert "runs as root" not in readme


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_only_the_dev_stage_ships_uv(rendered: Rendered, project_type: str) -> None:
    project_dir = rendered(f"project_type={project_type}")
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    # base, and the production image built on it, only ever mount uv.
    assert uv_copies(dockerfile) == {"dev": ["COPY --from=uv /uv /uvx /usr/local/bin/"]}
    by_name = stages(dockerfile)
    assert UV_MOUNT in by_name["base"]
    # Before anything in dev that might run it.
    dev = by_name["dev"]
    assert dev.index("COPY --from=uv ") < dev.index("\nRUN ")

    # CI keeps it out of the production image, wherever a later change copies it.
    ci = yaml.safe_load((project_dir / ".github/workflows/ci.yml").read_text())
    image = ci["jobs"].get("image", {"steps": []})
    checked = any(s.get("name") == "Verify the image has no uv" for s in image["steps"])
    assert checked is ("service" in by_name)


@pytest.mark.parametrize("answers", ANSWERS, ids=["defaults", "bare", "everything"])
def test_the_devcontainer_logs_missing_commands(
    rendered: Rendered, answers: tuple[str, ...]
) -> None:
    project_dir = rendered(*answers)
    # The playground's own copies, and the tests the playground runs on them.
    hook = project_dir / ".devcontainer/missing-commands.bash"
    assert (
        hook.read_bytes() == (ROOT / ".devcontainer/missing-commands.bash").read_bytes()
    )
    script = project_dir / "scripts/missing_commands"
    assert script.read_bytes() == (ROOT / "scripts/missing_commands").read_bytes()
    assert os.access(script, os.X_OK)
    tests = "tests/test_missing_commands.py"
    assert (project_dir / tests).read_bytes() == (TEMPLATE / tests).read_bytes()

    dev_stage = (
        (project_dir / ".devcontainer/Dockerfile").read_text().split(" AS dev\n")[-1]
    )
    assert (
        "COPY .devcontainer/missing-commands.bash /etc/missing-commands.bash\n"
        in dev_stage
    )
    assert "RUN echo '. /etc/missing-commands.bash' >> /etc/bash.bashrc\n" in dev_stage
    # Set after every RUN, so no build step loads it.
    after = dev_stage.split("ENV BASH_ENV=/etc/missing-commands.bash")[1]
    assert (
        "MISSING_COMMANDS_LOG=/workspace/.devcontainer/missing-commands.jsonl" in after
    )
    assert "\nRUN " not in after
    assert (
        "!.devcontainer/missing-commands.bash\n"
        in (project_dir / ".dockerignore").read_text()
    )
    gitignore = (project_dir / ".gitignore").read_text()
    assert "\n.devcontainer/missing-commands.jsonl\n" in gitignore
    # A volume: the log must not be in it.
    assert (
        "      - /workspace/.cache\n"
        in (project_dir / ".devcontainer/docker-compose.yml").read_text()
    )

    assert "scripts/missing_commands" in (project_dir / "AGENTS.md").read_text()
    assert "| `scripts/missing_commands` |" in (project_dir / "README.md").read_text()
