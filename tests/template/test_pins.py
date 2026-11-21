"""Render the github_action_lock and docker_image_lock answers and verify the pins."""

import re

import pytest
import yaml

from blueprint_kit.pins.catalog import Datasource, docker_image_name
from blueprint_kit.python.catalog import python_version_spec
from tests.paths import TEMPLATE
from tests.rendering import (
    ACTION_LOCKS,
    IMAGE_LOCKS,
    PINS,
    PROJECT_TYPES,
    PYTHON_VERSIONS,
    Rendered,
)
from tests.workflows import (
    SELF,
    SETUP_UV,
    action_callers,
    dependabot_misses_actions,
    setup_uv_version,
)

# What a rendered `uses:` line looks like for each github_action_lock answer:
# the repository, then an optional subdirectory, then the ref.
USES = {
    "major": r"(?P<name>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?@(?P<ref>[\w./-]+)",
    "version": r"(?P<name>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?@(?P<tag>v[\d.]+)",
    "sha": (
        r"(?P<name>[\w.-]+/[\w.-]+)(?:/[\w./-]+)?"
        r"@(?P<sha>[0-9a-f]{40}) # (?P<tag>\S+)"
    ),
}
# What CONTRIBUTING.md promises for each github_action_lock and
# docker_image_lock answer.
PIN_RULES = {
    ("sha", "digest"): ("pinned to commit SHAs", "pinned to version tags and digests"),
    ("version", "version"): ("pinned to release tags", "pinned to version tags -"),
    ("major", "latest"): (
        "float on their major versions",
        "float on their newest tags",
    ),
}


def test_every_action_lock_has_its_uses_line() -> None:
    assert list(USES) == ACTION_LOCKS


@pytest.mark.parametrize("python_version", PYTHON_VERSIONS)
@pytest.mark.parametrize("lock", IMAGE_LOCKS)
def test_pinned_images_render_for_each_lock(
    rendered: Rendered, lock: str, python_version: str
) -> None:
    # No network either: the images come from their snapshot, digests included.
    project_dir = rendered(
        f"docker_image_lock={lock}",
        f"python_version={python_version}",
    )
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
    expected = {
        "latest": [
            f"{images[key].package}:{images[key].floating_ref(str(images[key].version))}"
            for key in keys
        ],
        "version": [f"{images[key].package}:{images[key].version}" for key in keys],
        "digest": [
            f"{images[key].package}:{images[key].version}@{images[key].digest}"
            for key in keys
        ],
    }[lock]
    # base and dev build on earlier stages.
    assert sorted(pulled[: len(keys)]) == sorted(expected)


@pytest.mark.parametrize("lock", IMAGE_LOCKS)
def test_dependabot_leaves_the_node_major_alone(rendered: Rendered, lock: str) -> None:
    # engines.node renders from the image's major, so a Dependabot major bump
    # of the image alone would always fail the version-consistency test.
    project_dir = rendered(f"docker_image_lock={lock}")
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


@pytest.mark.parametrize("lock", IMAGE_LOCKS)
def test_ci_installs_the_containers_uv(rendered: Rendered, lock: str) -> None:
    # python-package: the only type whose workflows run every setup-uv.
    project_dir = rendered("project_type=python-package", f"docker_image_lock={lock}")
    uv = PINS[Datasource.DOCKER]["uv"]
    assert uv.version is not None
    tag = uv.floating_ref(uv.version) if lock == "latest" else uv.version
    assert action_callers(project_dir, SETUP_UV) == {
        "audit.yml:audit",
        "ci.yml:lint",
        "ci.yml:test",
        "ci.yml:build",
        "publish.yml:publish",
    }
    assert setup_uv_version(project_dir) == tag
    assert not dependabot_misses_actions(project_dir)


def test_workflow_templates_pin_no_action_themselves() -> None:
    # Every `uses:` goes through the action() macro, so pins.toml is the one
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
        text = text.replace("uses: {{ action(", "").replace(f"uses: {SELF}", "")
        assert "uses:" not in text, path.name


@pytest.mark.parametrize("lock", ACTION_LOCKS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_pinned_actions_render_for_each_lock(
    rendered: Rendered, project_type: str, lock: str
) -> None:
    # No network either: the actions come from their snapshot.
    project_dir = rendered(
        f"project_type={project_type}",
        f"github_action_lock={lock}",
    )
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
            match = re.fullmatch(r"\s+(?:- )?uses: " + USES[lock], line)
            assert match is not None, f"{path.name}: {line}"
            pin = pins[match["name"]]
            assert pin.version is not None
            groups = match.groupdict()
            assert groups.get("sha", pin.digest) == pin.digest, line
            assert groups.get("tag", pin.version) == pin.version, line
            floating = pin.floating_ref(pin.version)
            assert groups.get("ref", floating) == floating, line
            used.add(match["name"])
    assert {"actions/checkout", "astral-sh/setup-uv", "github/codeql-action"} <= used
    # zizmor accepts anything less than a SHA only with the config.
    assert (project_dir / ".github/zizmor.yml").is_file() is (lock != "sha")


@pytest.mark.parametrize(("action_lock", "image_lock"), list(PIN_RULES))
def test_docs_describe_the_chosen_pins(
    rendered: Rendered, action_lock: str, image_lock: str
) -> None:
    project_dir = rendered(
        f"github_action_lock={action_lock}",
        f"docker_image_lock={image_lock}",
    )
    contributing = " ".join((project_dir / "CONTRIBUTING.md").read_text().split())
    for promise in PIN_RULES[action_lock, image_lock]:
        assert promise in contributing
    for answers, promises in PIN_RULES.items():
        if answers != (action_lock, image_lock):
            for promise in promises:
                assert promise not in contributing
    dependabot = (project_dir / ".github/dependabot.yml").read_text()
    assert ("digests still update" in dependabot) is (image_lock == "digest")
