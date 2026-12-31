"""Generate whole projects and run their own gates - lint, types, tests - online."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from firstkeel_kit.components.catalog import component, component_choices
from tests.rendering import PROJECT_TYPES, PYTHON_VERSIONS, render, write_dirty_files

pytestmark = pytest.mark.online

# What the project's CI lint job runs: its own lockfiles, then scripts/lint -
# every check, not a list kept here that drifts from it. npm ci puts the
# project's pinned prettier in node_modules/.bin, which scripts/lint puts
# first on PATH - so the gate is the project's prettier, not this container's.
STATIC_GATES = (
    ["uv", "sync", "--locked"],
    ["npm", "ci", "--no-audit", "--no-fund"],
    ["scripts/lint"],
)
# What the project's CI runs - in parallel, its default number of workers.
PYTEST_GATE = ["scripts/test", "--online"]


def generate(project_dir: Path, *answers: str) -> None:
    """
    Render with the tasks on, then make the project a git repository.

    git init is the README's first step, and scripts/lint refuses to run
    without it: typos skips what .gitignore skips only in a git repository -
    here, the .venv, where crawlee ships a template pyproject.toml of its own.
    """
    result = render(project_dir, *answers, tasks=True)
    assert result.returncode == 0, result.stderr
    subprocess.run(["git", "init", "--quiet"], cwd=project_dir, check=True)


def gate_env() -> dict[str, str]:
    """This devcontainer's environment, less what would reach past the project."""
    # Its own .venv: UV_PROJECT_ENVIRONMENT would otherwise point uv sync at
    # this devcontainer's system interpreter, and a PYTHONPATH would reach past
    # the project's own code.
    # Its own coverage data too: with this devcontainer's COVERAGE_FILE, the
    # projects tested in parallel would all write into one file.
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "UV_PROJECT_ENVIRONMENT",
            "VIRTUAL_ENV",
            "PYTHONPATH",
            "COVERAGE_FILE",
            # This container's npm tools: the project resolves its own.
            "NODE_PATH",
        }
    }
    # A generated project runs Chromium sandboxed by default, which needs user
    # namespaces: its devcontainer's seccomp profile allows them, this one's
    # Docker default doesn't. Its own CI proves the sandbox; here, opt out.
    env["CHROMIUM_SANDBOX"] = "0"
    return env


def assert_gates_pass(project_dir: Path, *gates: list[str]) -> None:
    env = gate_env()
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
    # On the Python line each answer picks, which uv downloads if needed.
    generate(
        tmp_path,
        f"project_type={project_type}",
        f"python_version={python_version}",
    )
    assert_gates_pass(tmp_path, *STATIC_GATES, PYTEST_GATE)
    # uv reads the metadata without leaving build debris in the working tree.
    assert not list(tmp_path.glob("src/*.egg-info"))


def test_database_project_passes_its_static_gates(tmp_path: Path) -> None:
    # Only the embedded databases' tests run: the servers' need services this
    # devcontainer doesn't run.
    generate(
        tmp_path,
        f"databases={json.dumps(list(component_choices('databases').values()))}",
        "include_examples=true",
    )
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
            "tests/test_sqlite_migrations.py",
            "tests/test_duckdb_db.py",
            "tests/examples/",
        ],
    )


def test_object_storage_project_passes_its_static_gates(tmp_path: Path) -> None:
    # The console variant renders every RustFS file, its example included, and
    # Polars goes to runtime with object storage alone. Only the test that
    # needs no server runs: the others need a RustFS service this repository's
    # CI doesn't run. Deleting the example must leave the types passing too.
    generate(
        tmp_path,
        "object_storage=rustfs-console",
        'dataframes=["polars"]',
        "include_examples=true",
    )
    offline_test = [
        "uv",
        "run",
        "pytest",
        "-p",
        "no:cacheprovider",
        "tests/test_object_storage.py::test_connect_names_a_missing_bucket",
    ]
    assert_gates_pass(tmp_path, *STATIC_GATES, offline_test)
    delete_examples(tmp_path)
    assert_gates_pass(tmp_path, ["uv", "run", "mypy"], offline_test)


def test_a_written_migration_passes_every_gate(tmp_path: Path) -> None:
    # The README's steps for a first schema change: a model, then what
    # autogenerate writes for it - which the post-write hooks must leave
    # passing lint, strict mypy and the migration tests.
    project_dir = tmp_path / "project"
    generate(project_dir, 'databases=["sqlite"]')
    package = project_dir / "src/sample_project"
    (package / "users.py").write_text(
        '''"""The project's users."""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from sample_project.sqlite_sqlalchemy import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
'''
    )
    env_py = package / "sqlite_migrations/env.py"
    env_py.write_text(
        env_py.read_text().replace(
            "from alembic import context\n\n",
            "from alembic import context\n\nimport sample_project.users  # noqa: F401\n",
        )
    )
    # As the devcontainer runs them: its .venv synced, src/ on the path, the
    # database in the data folder - here, outside the project. Synced first,
    # not by `uv run`: CI's UV_NO_SYNC reaches the project, and left it empty.
    assert_gates_pass(project_dir, ["uv", "sync", "--locked"])
    env = gate_env() | {
        "PYTHONPATH": str(project_dir / "src"),
        "SQLITE_PATH": str(tmp_path / "development.sqlite3"),
    }
    migrate = ["uv", "run", "python", "-m", "sample_project.sqlite_migrations"]
    for arguments in (
        ["upgrade", "head"],
        ["revision", "--autogenerate", "-m", "Add users"],
        ["upgrade", "head"],
    ):
        run = subprocess.run(
            [*migrate, *arguments],
            cwd=project_dir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == 0, f"{arguments}\n{run.stdout}\n{run.stderr}"
    (migration,) = (package / "sqlite_migrations/versions").glob("*.py")
    assert migration.name.endswith("_add_users.py")
    assert 'op.create_table(\n        "users",' in migration.read_text()
    assert_gates_pass(project_dir, *STATIC_GATES, PYTEST_GATE)


def test_examples_pass_every_gate(tmp_path: Path) -> None:
    # Deleting the examples must leave every gate passing too.
    databases = component_choices("databases").values()
    with_example = [d for d in databases if component(d).example]
    assert all(component(d).service is None for d in with_example)
    generate(
        tmp_path,
        f"databases={json.dumps(with_example)}",
        "include_examples=true",
    )
    assert_gates_pass(tmp_path, *STATIC_GATES, PYTEST_GATE)
    delete_examples(tmp_path)
    assert_gates_pass(tmp_path, ["uv", "run", "mypy"], PYTEST_GATE)


@pytest.mark.parametrize("project_type", ["fastapi-service", "crawler-service"])
def test_lab_project_passes_every_gate(tmp_path: Path, project_type: str) -> None:
    # Both labs: their scripts under shellcheck, their YAML under prettier. The
    # collector and kubeconform check them in tests/e2e/test_lab_configs.py.
    generate(
        tmp_path,
        f"project_type={project_type}",
        f"lab={json.dumps(list(component_choices('lab').values()))}",
    )
    # Copier creates this machine's lab settings, which git never tracks: a
    # change there would cost the lab's image its commit.
    lab = tmp_path / "lab"
    assert (lab / ".env").read_text() == (lab / ".env.example").read_text()
    ignored = subprocess.run(
        ["git", "check-ignore", "lab/.env", "lab/.env.example"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ignored.stdout.split() == ["lab/.env"]
    assert_gates_pass(tmp_path, *STATIC_GATES, PYTEST_GATE)


def test_web_automation_project_passes_every_gate(tmp_path: Path) -> None:
    # Chromium included. Deleting the examples must leave every gate passing too.
    generate(
        tmp_path,
        f"web_automation={json.dumps(list(component_choices('web_automation').values()))}",
        "include_examples=true",
    )
    chromium = ["uv", "run", "playwright", "install", "--only-shell", "chromium"]
    assert_gates_pass(tmp_path, *STATIC_GATES, chromium, PYTEST_GATE)
    delete_examples(tmp_path)
    assert_gates_pass(tmp_path, ["uv", "run", "mypy"], PYTEST_GATE)


def test_notebook_project_passes_every_gate(tmp_path: Path) -> None:
    # The starter notebook passes lint - marimo's own format included - and
    # marimo's check, and the suite runs it.
    generate(
        tmp_path,
        f"notebooks={json.dumps(list(component_choices('notebooks').values()))}",
    )
    marimo_check = ["uv", "run", "marimo", "check", "--strict", "notebooks"]
    assert_gates_pass(tmp_path, *STATIC_GATES, marimo_check, PYTEST_GATE)


def test_dataframe_project_passes_every_gate(tmp_path: Path) -> None:
    # Strict mypy must accept each library: pandas through its stubs, PyArrow
    # through its override.
    generate(
        tmp_path,
        'databases=["sqlite"]',
        f"dataframes={json.dumps(list(component_choices('dataframes').values()))}",
    )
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
    # scratchpad/ full of dirty files must pass every real entry point.
    generate(tmp_path)
    write_dirty_files(tmp_path / "scratchpad")
    subprocess.run(["git", "add", "--all"], cwd=tmp_path, check=True)
    assert_gates_pass(
        tmp_path,
        ["uv", "sync", "--locked"],
        [".githooks/pre-commit"],
        ["scripts/lint"],
        ["scripts/test"],
    )
