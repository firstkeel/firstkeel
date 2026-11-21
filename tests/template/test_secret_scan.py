"""
The generated project's secret scan: betterleaks over git, with `.betterleaks.toml`.

The pre-commit hook scans what a commit adds, `scripts/lint` every commit in the
history. Each test runs the gate's own `check` line, so a gate that stops calling the
scan fails here.
"""

import json
import re
import secrets
import shutil
import string
import subprocess
from pathlib import Path

import pytest

from blueprint_kit.components.catalog import component_choices
from tests.rendering import PROJECT_TYPES, render

HOOK = ".githooks/pre-commit"
LINT = "scripts/lint"
# scan_secrets' own exit code for a leak; betterleaks' errors exit 1.
LEAK = 3


def made_up_token() -> str:
    """A GitHub classic token's shape, new each run, so no test file holds one."""
    alphabet = string.ascii_letters + string.digits
    return "ghp_" + "".join(secrets.choice(alphabet) for _ in range(36))


def git(project_dir: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=project_dir, check=True, capture_output=True)


def commit(project_dir: Path, message: str) -> None:
    git(project_dir, "add", "--all")
    git(
        project_dir,
        "-c",
        "user.name=Sample Owner",
        "-c",
        "user.email=owner@example.com",
        "commit",
        "--quiet",
        "--no-verify",
        "--message",
        message,
    )


def run_gate(project_dir: Path, gate: str) -> subprocess.CompletedProcess[str]:
    """The gate's secret-scan line, with the project's scripts/lib.sh sourced."""
    assert shutil.which("betterleaks"), "betterleaks not on PATH - see scripts/lib.sh"
    source = (project_dir / gate).read_text()
    (line,) = re.findall(r"^check (scan_secret\S* ?.*)$", source, re.MULTILINE)
    # Named scripts/lint, so lib.sh's cd lands on the project root.
    return subprocess.run(
        ["sh", "-c", f". scripts/lib.sh && {line}", "scripts/lint"],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A render with one commit, as setup_git leaves it."""
    result = render(tmp_path)
    assert result.returncode == 0, result.stderr
    git(tmp_path, "init", "--quiet")
    commit(tmp_path, "Initial commit")
    return tmp_path


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_a_render_passes_its_own_secret_scan(tmp_path: Path, project_type: str) -> None:
    # Every database: their throwaway passwords in .env.example and CI are the
    # values .betterleaks.toml allows.
    result = render(
        tmp_path,
        f"project_type={project_type}",
        f"databases={json.dumps(list(component_choices('databases').values()))}",
    )
    assert result.returncode == 0, result.stderr
    git(tmp_path, "init", "--quiet")
    git(tmp_path, "add", "--all")
    staged = run_gate(tmp_path, HOOK)
    assert staged.returncode == 0, staged.stdout + staged.stderr
    commit(tmp_path, "Initial commit")
    history = run_gate(tmp_path, LINT)
    assert history.returncode == 0, history.stdout + history.stderr


def test_the_hook_fails_a_staged_secret(project: Path) -> None:
    token = made_up_token()
    (project / "settings.env").write_text(f"GH_TOKEN={token}\n")
    git(project, "add", "settings.env")
    run = run_gate(project, HOOK)
    assert run.returncode == LEAK, run.stdout + run.stderr
    assert "settings.env" in run.stdout
    # Redacted: the scan must not leak the secret into a terminal or CI log.
    assert token not in run.stdout + run.stderr
    # The failure names the fix.
    assert "Revoke it" in run.stderr
    assert "betterleaks:allow" in run.stderr


def test_the_hook_checks_the_staged_copy_not_the_working_tree(project: Path) -> None:
    # The secret is on disk but not in the commit, so nothing leaks.
    (project / "settings.env").write_text(f"GH_TOKEN={made_up_token()}\n")
    run = run_gate(project, HOOK)
    assert run.returncode == 0, run.stdout + run.stderr


def test_the_history_scan_finds_a_secret_a_later_commit_deleted(project: Path) -> None:
    (project / "settings.env").write_text(f"GH_TOKEN={made_up_token()}\n")
    commit(project, "Add settings")
    (project / "settings.env").unlink()
    commit(project, "Remove settings")
    run = run_gate(project, LINT)
    assert run.returncode == LEAK, run.stdout + run.stderr


def test_the_allowlist_takes_exact_values_only(project: Path) -> None:
    # A real secret that merely starts like a placeholder still fails. The
    # line below only builds one at run time, so this repository's scan allows
    # it; the comment stays in this file, not in the settings.env it writes.
    (project / "settings.env").write_text(
        f'POSTGRES_PASSWORD="dev-only-password-{made_up_token()}"\n'  # betterleaks:allow
    )
    git(project, "add", "settings.env")
    run = run_gate(project, HOOK)
    assert run.returncode == LEAK, run.stdout + run.stderr


def test_a_shallow_clone_fails_the_history_scan(
    project: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    # It would pass on the one commit it has, whatever the others hold.
    (project / "notes.txt").write_text("second\n")
    commit(project, "Second commit")
    clone = tmp_path_factory.mktemp("shallow") / "clone"
    git(project, "clone", "--quiet", "--depth", "1", project.as_uri(), str(clone))
    run = run_gate(clone, LINT)
    assert run.returncode == 1, run.stdout + run.stderr
    assert "shallow clone" in run.stderr
    assert "git fetch --unshallow" in run.stderr
