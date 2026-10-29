"""Run scripts/setup_git on a copy of a render - git init, identity and origin, never overwriting."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.rendering import Rendered

EMAIL = "owner@example.com"  # tests.rendering's target_email answer
NAME = "sample-owner"  # and its target_name
ORIGIN = "https://github.com/sample-owner/sample-project"  # and its repo_name


@pytest.fixture
def git_env(tmp_path: Path) -> dict[str, str]:
    """An environment whose global git config is an empty file of the test's own."""
    home = tmp_path / "home"
    home.mkdir()
    global_config = home / ".gitconfig"
    global_config.touch()
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    return {
        **env,
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(global_config),
        "GIT_CONFIG_NOSYSTEM": "1",
    }


def copy_of(rendered: Rendered, destination: Path, *answers: str) -> Path:
    # The shared render must stay read-only: the script writes .git into it.
    project = destination / "project"
    shutil.copytree(rendered(*answers), project)
    return project


def run(command: list[str], cwd: Path, env: dict[str, str]) -> str:
    result = subprocess.run(
        command, cwd=cwd, env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def setup_git(
    project: Path, env: dict[str, str], cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(project / "scripts/setup_git")],
        cwd=cwd or project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def local_config(project: Path, env: dict[str, str], key: str) -> str:
    result = subprocess.run(
        ["git", "config", "--local", "--get", key],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip()


def test_initializes_main_with_the_answers(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    # From another directory too: the script works from the project root.
    result = setup_git(project, git_env, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert run(["git", "symbolic-ref", "--short", "HEAD"], project, git_env) == "main"
    assert local_config(project, git_env, "user.email") == EMAIL
    assert local_config(project, git_env, "user.name") == NAME
    assert local_config(project, git_env, "remote.origin.url") == ORIGIN
    # Never committed: it only holds the answers, for a one-off run.
    run(["git", "check-ignore", "--quiet", "scripts/setup_git"], project, git_env)
    assert (project / "README.md").read_text().count("scripts/setup_git") == 1


def test_a_second_run_changes_nothing(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    assert setup_git(project, git_env).returncode == 0
    config = (project / ".git/config").read_text()
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert "skipping 'git init'" in result.stdout
    assert (project / ".git/config").read_text() == config


def test_keeps_an_existing_repository_and_identity(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    run(["git", "init", "--initial-branch=trunk"], project, git_env)
    run(["git", "config", "user.email", "local@example.com"], project, git_env)
    run(["git", "config", "--global", "user.name", "Global Name"], project, git_env)
    fork = "https://github.com/someone-else/fork"
    run(["git", "remote", "add", "origin", fork], project, git_env)
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert run(["git", "symbolic-ref", "--short", "HEAD"], project, git_env) == "trunk"
    assert local_config(project, git_env, "user.email") == "local@example.com"
    # The global name wins: none is written into the repository.
    assert local_config(project, git_env, "user.name") == ""
    assert "keeping user.name - already set in file:" in result.stdout
    assert local_config(project, git_env, "remote.origin.url") == fork


def test_refuses_a_project_inside_another_repository(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    run(["git", "init"], tmp_path, git_env)
    parent_config = (tmp_path / ".git/config").read_text()
    result = setup_git(project, git_env)
    assert result.returncode == 1
    assert "is inside the git repository" in result.stderr
    assert not (project / ".git").exists()
    assert (tmp_path / ".git/config").read_text() == parent_config


def test_answers_reach_git_verbatim(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    # is_email lets shell syntax through: quoted, it must stay inert text.
    email = "o'brien$(touch${IFS}pwned)`touch${IFS}pwned`@example.com"
    project = copy_of(rendered, tmp_path, f"target_email={email}")
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert local_config(project, git_env, "user.email") == email
    assert not (project / "pwned").exists()
