"""Render the package_set and version_constraint answers and verify the packages."""

import json
import tomllib

import pytest
from future_package.components.catalog import component_choices

from tests.rendering import PINNED_VERSIONS, Rendered, python_requirements


@pytest.mark.parametrize(
    ("package_set", "extras"), [("essential", False), ("all", True)]
)
def test_package_set_selects_the_packages(
    rendered: Rendered, package_set: str, extras: bool
) -> None:
    project_dir = rendered(f"package_set={package_set}")
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    package = json.loads((project_dir / "package.json").read_text())
    pyjokes = f"pyjokes>={PINNED_VERSIONS['python']['pyjokes']}"
    assert (pyjokes in project["dependency-groups"]["dev"]) is extras
    assert ("is-odd" in package["devDependencies"]) is extras
    # "minimum" is the default answer: floors, never exact pins.
    assert all(">=" in requirement for requirement in python_requirements(project))
    assert all(v.startswith("^") for v in package["devDependencies"].values())
    # The lockfiles come from the tasks, which the renders skip - never from
    # a template.
    assert not (project_dir / "uv.lock").exists()
    assert not (project_dir / "package-lock.json").exists()


def test_fixed_pins_the_pinned_versions(rendered: Rendered) -> None:
    # No network: the versions come from the snapshot shipped with the template.
    # Every harness and web tool too, so every npm pin is rendered - and a
    # package, so the build system's are.
    project_dir = rendered(
        "project_type=python-package",
        "package_set=all",
        "version_constraint=fixed",
        f"harnesses={json.dumps(list(component_choices('harnesses').values()))}",
        f"web_automation={json.dumps(list(component_choices('web_automation').values()))}",
    )
    pyproject = (project_dir / "pyproject.toml").read_text()
    project = tomllib.loads(pyproject)
    package = json.loads((project_dir / "package.json").read_text())
    agents = json.loads((project_dir / ".devcontainer/agents/package.json").read_text())
    build = project["build-system"]["requires"]
    for requirement in [*python_requirements(project), *build]:
        name, version = requirement.split("==")
        assert PINNED_VERSIONS["python"][name.split("[")[0]] == version, requirement
    # The lint tools and the agent CLIs between them render every npm pin.
    assert {
        **package["devDependencies"],
        **agents["devDependencies"],
    } == PINNED_VERSIONS["npm"]
    assert "these pin exact versions." in pyproject
