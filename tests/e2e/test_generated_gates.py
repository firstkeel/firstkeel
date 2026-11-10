"""Generate whole projects and run their own gates - lint, types, tests - online."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from blueprint_kit.components.catalog import component, component_choices
from tests.rendering import PROJECT_TYPES, PYTHON_VERSIONS, render, write_dirty_files

pytestmark = pytest.mark.online

# What a generated project runs before its tests: it installs from its own
# lockfile, then lint and the strict type check. (prettier is left to the
# generated project's CI; typos and zizmor run on the renders in
# tests/template/test_linters.py.)
STATIC_GATES = (
    ["uv", "sync", "--locked"],
    ["uv", "run", "ruff", "check", "."],
    ["uv", "run", "ruff", "format", "--check", "."],
    ["uv", "run", "rumdl", "check", "."],
    ["uv", "run", "tombi", "format", "--check", "."],
    ["uv", "run", "tombi", "lint", "--error-on-warnings", "."],
    ["uv", "run", "validate-pyproject", "pyproject.toml"],
    ["uv", "run", "mypy"],
)
# What the project's CI runs - in parallel, its default number of workers.
PYTEST_GATE = ["scripts/test", "--online"]


def init_git(project_dir: Path) -> None:
    """
    Make the project a git repository - the README's first step.

    The linters skip what .gitignore skips only in a git repository - here,
    the .venv, where crawlee ships a template pyproject.toml of its own.
    """
    subprocess.run(["git", "init", "--quiet"], cwd=project_dir, check=True)


def assert_gates_pass(project_dir: Path, *gates: list[str]) -> None:
    # Its own .venv: UV_PROJECT_ENVIRONMENT would otherwise point uv sync at
    # this devcontainer's system interpreter, and a PYTHONPATH would reach past
    # the project's own code.
    # Its own coverage data too: with this devcontainer's COVERAGE_FILE, the
    # projects tested in parallel would all write into one file.
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {"UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "PYTHONPATH", "COVERAGE_FILE"}
    }
    # A generated project runs Chromium sandboxed by default, which needs user
    # namespaces: its devcontainer's seccomp profile allows them, this one's
    # Docker default doesn't. Its own CI proves the sandbox; here, opt out.
    env["CHROMIUM_SANDBOX"] = "0"
    for gate in gates:
        run = subprocess.run(
            gate, cwd=project_dir, env=env, capture_output=True, text=True, check=False
        )
        assert run.returncode == 0, f"{' '.join(gate)}\n{run.stdout}\n{run.stderr}"


def delete_examples(project_dir: Path) -> None:
    """What the README tells a user to do once they're done with the examples."""
    shutil.rmtree(project_dir / "src/sample_project/examples")
    shutil.rmtree(project_dir / "tests/examples")


@pytest.mark.parametrize("python_version", PYTHON_VERSIONS)
@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_generated_project_passes_its_own_gates(
    tmp_path: Path, project_type: str, python_version: str
) -> None:
    # The end-to-end proof for a type: what it generates passes its own
    # STATIC_GATES and 100%-coverage tests - on the Python line each answer
    # picks, which uv downloads if this devcontainer doesn't run it.
    result = render(
        tmp_path,
        f"project_type={project_type}",
        f"python_version={python_version}",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    init_git(tmp_path)
    assert_gates_pass(tmp_path, *STATIC_GATES, PYTEST_GATE)
    # uv reads the metadata without leaving build debris in the working tree.
    assert not list(tmp_path.glob("src/*.egg-info"))


def test_database_project_passes_its_static_gates(tmp_path: Path) -> None:
    # Every database's driver locks and installs, and the connection modules
    # pass lint and the strict type check. Only the embedded databases' tests
    # run here: the servers' need the database services - the devcontainer's,
    # or CI's service containers - which this devcontainer doesn't run.
    result = render(
        tmp_path,
        f"databases={json.dumps(list(component_choices('databases').values()))}",
        "include_examples=true",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    assert_gates_pass(
        tmp_path,
        *STATIC_GATES,
        [
            "uv",
            "run",
            "pytest",
            "-p",
            "no:cacheprovider",
            "tests/test_sqlite_db.py",
            "tests/test_sqlite_sqlalchemy.py",
            "tests/test_duckdb_db.py",
            "tests/examples/",
        ],
    )


def test_examples_pass_every_gate(tmp_path: Path) -> None:
    # Starter examples live in the package so that every standard applies to
    # them - 100% coverage included. Their databases are embedded ones, so the
    # whole suite runs here. Deleting them must leave every gate passing too.
    databases = component_choices("databases").values()
    with_example = [d for d in databases if component(d).example]
    assert all(component(d).service is None for d in with_example)
    result = render(
        tmp_path,
        f"databases={json.dumps(with_example)}",
        "include_examples=true",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    assert_gates_pass(tmp_path, *STATIC_GATES, PYTEST_GATE)
    delete_examples(tmp_path)
    assert_gates_pass(tmp_path, ["uv", "run", "mypy"], PYTEST_GATE)


def test_web_automation_project_passes_every_gate(tmp_path: Path) -> None:
    # Both tools, their examples and the agents' browser: the lockfiles
    # resolve, and the whole suite runs for real - Chromium included, the
    # build the project's own playwright names, on the system libraries this
    # devcontainer has (and CI installs). Deleting the examples must leave
    # every gate passing too.
    result = render(
        tmp_path,
        f"web_automation={json.dumps(list(component_choices('web_automation').values()))}",
        "include_examples=true",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    init_git(tmp_path)
    chromium = ["uv", "run", "playwright", "install", "--only-shell", "chromium"]
    assert_gates_pass(tmp_path, *STATIC_GATES, chromium, PYTEST_GATE)
    delete_examples(tmp_path)
    assert_gates_pass(tmp_path, ["uv", "run", "mypy"], PYTEST_GATE)


def test_notebook_project_passes_every_gate(tmp_path: Path) -> None:
    # The starter notebook passes lint - marimo's own format included - and
    # marimo's check, and the suite runs it.
    result = render(
        tmp_path,
        f"notebooks={json.dumps(list(component_choices('notebooks').values()))}",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    init_git(tmp_path)
    marimo_check = ["uv", "run", "marimo", "check", "--strict", "notebooks"]
    assert_gates_pass(tmp_path, *STATIC_GATES, marimo_check, PYTEST_GATE)


def test_dataframe_project_passes_every_gate(tmp_path: Path) -> None:
    # Every library imported, so strict mypy has to accept each - pandas
    # through its stubs, PyArrow through its override, Polars by itself - and
    # run, on the project's own suite, where a warning fails the test.
    result = render(
        tmp_path,
        'databases=["sqlite"]',
        f"dataframes={json.dumps(list(component_choices('dataframes').values()))}",
        tasks=True,
    )
    assert result.returncode == 0, result.stderr
    init_git(tmp_path)
    (tmp_path / "src/sample_project/frames.py").write_text(
        '''"""Use every dataframe library."""

import pandas as pd
import polars as pl
import pyarrow as pa


def rows() -> int:
    """Count a row in each of them."""
    frame = pd.DataFrame({"a": [1]})
    # PyArrow's values are Any: strict mypy wants them narrowed.
    arrow_rows = int(pa.table(frame).num_rows)
    return len(frame) + pl.DataFrame({"a": [1]}).height + arrow_rows
'''
    )
    (tmp_path / "tests/test_frames.py").write_text(
        '''"""Run every dataframe library."""

from sample_project.frames import rows


def test_rows() -> None:
    assert rows() == 3
'''
    )
    assert_gates_pass(tmp_path, *STATIC_GATES, PYTEST_GATE)


def test_scratchpad_is_exempt_from_every_gate(tmp_path: Path) -> None:
    # The real entry points over a scratchpad/ full of dirty files: the
    # pre-commit hook with them staged, then scripts/lint and scripts/test -
    # what the pre-push hook and CI run.
    result = render(tmp_path, tasks=True)
    assert result.returncode == 0, result.stderr
    init_git(tmp_path)
    write_dirty_files(tmp_path / "scratchpad")
    subprocess.run(["git", "add", "--all"], cwd=tmp_path, check=True)
    assert_gates_pass(
        tmp_path,
        ["uv", "sync", "--locked"],
        [".githooks/pre-commit"],
        ["scripts/lint"],
        ["scripts/test"],
    )
