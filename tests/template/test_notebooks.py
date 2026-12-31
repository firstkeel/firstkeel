"""Render the notebooks answers and verify the editor, files and lint rules they bring."""

import json
import re
import tomllib

import pytest
import yaml

from firstkeel_kit.pins.catalog import Datasource
from tests.rendering import PINS, PROJECT_TYPES, Rendered

MARIMO_FILES = ("notebooks/explore.py", "tests/test_notebooks.py")


def jsonc(text: str) -> object:
    """Parse devcontainer.json - JSON with whole-line `//` comments."""
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.MULTILINE))


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
@pytest.mark.parametrize("notebooks", [[], ["marimo"]])
def test_notebooks_decide_the_setup(
    rendered: Rendered, project_type: str, notebooks: list[str]
) -> None:
    # Offered to every project type alike.
    project_dir = rendered(
        f"project_type={project_type}", f"notebooks={json.dumps(notebooks)}"
    )
    marimo = "marimo" in notebooks
    for relative in MARIMO_FILES:
        assert (project_dir / relative).is_file() is marimo
    assert (project_dir / "notebooks").exists() is marimo
    if marimo:
        notebook = (project_dir / "notebooks/explore.py").read_text()
        compile(notebook, "explore.py", "exec")
        assert "from sample_project.starter_sample import greet\n" in notebook
        # Written with the pinned marimo - `marimo check` wants the line.
        version = PINS[Datasource.PYPI]["marimo"].version
        assert f'__generated_with = "{version}"\n' in notebook

    # A dev tool: in the dev group, never at runtime.
    project = tomllib.loads((project_dir / "pyproject.toml").read_text())
    runtime = project["project"]["dependencies"]
    # `include-group` entries aside.
    dev = [r for r in project["dependency-groups"]["dev"] if isinstance(r, str)]
    assert not [r for r in runtime if r.startswith("marimo")]
    assert bool([r for r in dev if r.startswith("marimo")]) is marimo
    ignores = project["tool"]["ruff"]["lint"]["per-file-ignores"]
    assert ("notebooks/*" in ignores) is marimo

    # The editor's port, forwarded by VS Code - never published by compose.
    devcontainer = jsonc((project_dir / ".devcontainer/devcontainer.json").read_text())
    assert isinstance(devcontainer, dict)
    assert (2718 in devcontainer.get("forwardPorts", [])) is marimo
    extensions = devcontainer["customizations"]["vscode"]["extensions"]
    assert ("marimo-team.vscode-marimo" in extensions) is marimo
    compose = yaml.safe_load(
        (project_dir / ".devcontainer/docker-compose.yml").read_text()
    )
    assert "ports" not in compose["services"]["workspace"]
    # Its snapshots and caches stay in the container, off the host.
    volumes = compose["services"]["workspace"]["volumes"]
    assert ("/workspace/notebooks/__marimo__" in volumes) is marimo
    gitignore = (project_dir / ".gitignore").read_text().splitlines()
    assert ("__marimo__/" in gitignore) is marimo
    # The production image takes src/ only - never the notebooks.
    assert "notebooks" not in (project_dir / ".dockerignore").read_text()

    readme = (project_dir / "README.md").read_text()
    assert ("\n## Notebooks\n" in readme) is marimo
    assert ("`uv run marimo edit notebooks`" in readme) is marimo
    agents_md = (project_dir / "AGENTS.md").read_text()
    assert ("## Notebooks (marimo)" in agents_md) is marimo

    answers = yaml.safe_load((project_dir / ".copier-answers.yml").read_text())
    assert answers["notebooks"] == notebooks
    assert not list(project_dir.rglob("*.jinja"))
