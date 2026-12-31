"""Render the pins: every image by digest, every action by commit SHA."""

import re

import pytest
import yaml

from firstkeel_kit.pins.catalog import Datasource, docker_image_name
from firstkeel_kit.python.catalog import python_version_spec
from tests.paths import TEMPLATE
from tests.rendering import PINS, PROJECT_TYPES, PYTHON_VERSIONS, Rendered
from tests.workflows import (
    SELF,
    SETUP_UV,
    action_callers,
    dependabot_misses_actions,
    setup_uv_version,
)

# A rendered `uses:` line: the repository, an optional subdirectory, then the
# commit SHA with its release tag in the comment Dependabot keeps current.
USES = (
    r"(?P<name>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?"
    r"@(?P<sha>[0-9a-f]{40}) # (?P<tag>\S+)"
)


@pytest.mark.parametrize("python_version", PYTHON_VERSIONS)
def test_pinned_images_render(rendered: Rendered, python_version: str) -> None:
    # No network either: the images come from their snapshot, digests included.
    project_dir = rendered(f"python_version={python_version}")
    dockerfile = (project_dir / ".devcontainer/Dockerfile").read_text()
    pulled = [
        line.split()[1] for line in dockerfile.splitlines() if line.startswith("FROM ")
    ]
    # The answer's own python image, never the other line's.
    keys = [
        "uv",
        "node",
        "hadolint",
        "shellcheck",
        "betterleaks",
        python_version_spec(python_version).image,
    ]
    images = PINS[Datasource.DOCKER]
    expected = [
        f"{images[key].package}:{images[key].version}@{images[key].digest}"
        for key in keys
    ]
    # base and dev build on earlier stages.
    assert sorted(pulled[: len(keys)]) == sorted(expected)


def test_dependabot_leaves_the_node_major_alone(rendered: Rendered) -> None:
    # engines.node renders from the image's major, so a Dependabot major bump
    # of the image alone would always fail the version-consistency test.
    project_dir = rendered()
    dependabot = yaml.safe_load((project_dir / ".github/dependabot.yml").read_text())
    [docker] = [
        update
        for update in dependabot["updates"]
        if update["package-ecosystem"] == "docker"
    ]
    assert {
        "dependency-name": docker_image_name("node"),
        "update-types": ["version-update:semver-major"],
    } in docker["ignore"]


def test_ci_installs_the_containers_uv(rendered: Rendered) -> None:
    # python-package: the only type whose workflows run every setup-uv.
    project_dir = rendered("project_type=python-package")
    uv = PINS[Datasource.DOCKER]["uv"]
    assert action_callers(project_dir, SETUP_UV) == {
        "audit.yml:audit",
        "ci.yml:lint",
        "ci.yml:test",
        "ci.yml:build",
        "publish.yml:publish",
    }
    # The tag, not the digest that follows it on the FROM line.
    assert setup_uv_version(project_dir) == uv.version
    assert not dependabot_misses_actions(project_dir)


def test_workflow_templates_pin_no_action_themselves() -> None:
    # Every `uses:` goes through github_action(), so pins.toml is the one
    # place the template's SHAs live - or names a local action, which runs at
    # the workflow's own commit.
    for path in (TEMPLATE / ".github/workflows").iterdir():
        assert path.name.endswith(".jinja"), path.name
    paths = [
        *(TEMPLATE / ".github/workflows").iterdir(),
        *(TEMPLATE / ".github/actions").glob("*/action.yml*"),
    ]
    for path in paths:
        text = path.read_text()
        assert not re.search(r"@[0-9a-f]{40}", text), path.name
        text = text.replace("uses: {{ github_action(", "").replace(f"uses: {SELF}", "")
        assert "uses:" not in text, path.name


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_pinned_actions_render(rendered: Rendered, project_type: str) -> None:
    # No network either: the actions come from their snapshot.
    project_dir = rendered(f"project_type={project_type}")
    pins = {pin.package: pin for pin in PINS[Datasource.GITHUB_TAGS].values()}
    used = set()
    paths = [
        *(project_dir / ".github/workflows").glob("*.yml"),
        *(project_dir / ".github/actions").glob("*/action.yml"),
    ]
    for path in paths:
        for line in path.read_text().splitlines():
            if "uses:" not in line or f"uses: {SELF}" in line:
                continue
            match = re.fullmatch(r"\s+(?:- )?uses: " + USES, line)
            assert match is not None, f"{path.name}: {line}"
            pin = pins[match["name"]]
            assert (match["sha"], match["tag"]) == (pin.digest, pin.version), line
            used.add(match["name"])
    assert {"actions/checkout", "astral-sh/setup-uv", "github/codeql-action"} <= used
    # zizmor's unpinned-uses audit passes on SHAs with its defaults.
    assert not (project_dir / ".github/zizmor.yml").exists()


def test_docs_describe_the_pins(rendered: Rendered) -> None:
    contributing = " ".join((rendered() / "CONTRIBUTING.md").read_text().split())
    assert "pinned to commit SHAs" in contributing
    assert "pinned to version tags and digests" in contributing
