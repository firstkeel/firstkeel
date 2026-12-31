"""Unit tests for the executables list - reading its file and naming its paths as rendered."""

from pathlib import Path

import pytest
from jinja2 import Environment

from firstkeel_kit.components.catalog import component_stack
from firstkeel_kit.executables import (
    ExecutablesError,
    executable_paths,
    load_executables,
    rendered_paths,
)
from firstkeel_kit.releases import release_workflows

PATHS = [
    ".githooks/pre-commit",
    "scripts/audit.jinja",
    "scripts/{% if 'distributable' in features %}check_build{% endif %}.jinja",
    "src/{{ package_name }}/tool",
    "{% if use_examples %}examples{% endif %}/run",
]


def test_renders_names_as_copier_does() -> None:
    variables = {"features": [], "package_name": "pkg", "use_examples": False}
    # The suffix comes off, a templated part renders, and an empty one skips
    # the file - a folder's as much as a file's.
    assert rendered_paths(Environment(), variables, PATHS) == [
        ".githooks/pre-commit",
        "scripts/audit",
        "src/pkg/tool",
    ]
    variables = {**variables, "features": ["distributable"], "use_examples": True}
    assert "scripts/check_build" in rendered_paths(Environment(), variables, PATHS)
    assert "examples/run" in rendered_paths(Environment(), variables, PATHS)


def test_a_template_gets_the_names_of_its_own_render() -> None:
    environment = Environment()
    environment.globals["executable_paths"] = executable_paths
    environment.globals["release_workflows"] = release_workflows
    # The lab's scripts are gated on the components' facts.
    environment.globals["component_stack"] = component_stack
    template = environment.from_string("{{ executable_paths() | join(' ') }}")
    names = template.render(features=[], components=["cli"]).split()
    assert "scripts/lint" in names
    assert "scripts/check_build" not in names
    assert "scripts/first_release" not in names
    package = template.render(features=["distributable"], components=["cli"])
    assert "scripts/check_build" in package
    assert "scripts/first_release" in package
    labs = template.render(
        features=[], components=["crawler-service", "opentelemetry", "lab-kind"]
    ).split()
    assert {"lab/kind/up", "lab/kind/run", "lab/kind/down"} <= set(labs)
    assert not any(name.startswith("lab/compose/") for name in labs)


@pytest.mark.parametrize("content", ["", "paths = 'scripts/lint'\n", "paths = [1]\n"])
def test_a_broken_file_names_the_fix(tmp_path: Path, content: str) -> None:
    path = tmp_path / "executables.toml"
    path.write_text(content)
    with pytest.raises(ExecutablesError, match="scripts/update_executables"):
        load_executables(path)
