"""
The generated project's secret scan: betterleaks over git, with `.betterleaks.toml`.

The pre-commit hook scans what a commit adds, `scripts/lint` every commit in the
history. Each test runs the gate's own `check` line, so a gate that stops calling the
scan fails here.
"""

import json
import os
import re
import secrets
import shutil
import string
import subprocess
from pathlib import Path

import pytest

from blueprint_kit.components.catalog import component_choices
from tests.rendering import PROJECT_TYPES, Rendered

HOOK = ".githooks/pre-commit"
LINT = "scripts/lint"
# scan_secrets' own exit code for a leak; betterleaks' errors exit 1.
LEAK = 3


def made_up_token() -> str:
    """A GitHub classic token's shape, new each run, so no test file holds one."""
    alphabet = string.ascii_letters + string.digits
    return "ghp_" + "".join(secrets.choice(alphabet) for _ in range(36))


def git(project_dir: Path, *args: str) -> None:
    """Git with an identity, which commits and merges need and CI has none of."""
    identity = ("-c", "user.name=Sample Owner", "-c", "user.email=owner@example.com")
    subprocess.run(
        ["git", *identity, *args], cwd=project_dir, check=True, capture_output=True
    )


def commit(project_dir: Path, message: str) -> None:
    git(project_dir, "add", "--all")
    git(project_dir, "commit", "--quiet", "--no-verify", "--message", message)


def run_gate(
    project_dir: Path, gate: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """The gate's secret-scan line, with the project's scripts/lib.sh sourced."""
    assert shutil.which("betterleaks", path=(env or os.environ).get("PATH")), (
        "betterleaks not on PATH - see scripts/lib.sh"
    )
    source = (project_dir / gate).read_text()
    (line,) = re.findall(r"^check (scan_\w*secret\w*.*)$", source, re.MULTILINE)
    # Named scripts/lint, so lib.sh's cd lands on the project root.
    return subprocess.run(
        ["sh", "-c", f". scripts/lib.sh && {line}", "scripts/lint"],
        cwd=project_dir,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


@pytest.fixture
def project(rendered_copy: Rendered) -> Path:
    """A render with one commit, as setup_git leaves it."""
    project_dir = rendered_copy()
    git(project_dir, "init", "--quiet")
    commit(project_dir, "Initial commit")
    return project_dir


@pytest.mark.parametrize("project_type", PROJECT_TYPES)
def test_a_render_passes_its_own_secret_scan(
    rendered_copy: Rendered, project_type: str
) -> None:
    # Every database: their throwaway passwords in .env.example and CI are the
    # values .betterleaks.toml allows.
    project_dir = rendered_copy(
        f"project_type={project_type}",
        f"databases={json.dumps(list(component_choices('databases').values()))}",
    )
    git(project_dir, "init", "--quiet")
    git(project_dir, "add", "--all")
    staged = run_gate(project_dir, HOOK)
    assert staged.returncode == 0, staged.stdout + staged.stderr
    commit(project_dir, "Initial commit")
    history = run_gate(project_dir, LINT)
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


def test_the_history_scan_finds_a_secret_a_merge_added(project: Path) -> None:
    # Only the merge commit holds it, as a conflict resolution can;
    # betterleaks skips merge patches by default.
    git(project, "checkout", "--quiet", "-b", "side")
    (project / "side.txt").write_text("side\n")
    commit(project, "Side")
    git(project, "checkout", "--quiet", "-")
    (project / "main.txt").write_text("main\n")
    commit(project, "Main")
    git(project, "merge", "--quiet", "--no-ff", "--no-commit", "side")
    (project / "settings.env").write_text(f"GH_TOKEN={made_up_token()}\n")
    commit(project, "Merge side")
    run = run_gate(project, LINT)
    assert run.returncode == LEAK, run.stdout + run.stderr
    assert "settings.env" in run.stdout


def test_the_hook_fails_when_git_cannot_read_the_index(
    project: Path, tmp_path: Path
) -> None:
    # An empty patch scans clean, so the gate has to report git diff's failure.
    index = tmp_path / "index"
    index.write_text("not an index\n")
    run = run_gate(project, HOOK, {**os.environ, "GIT_INDEX_FILE": str(index)})
    assert run.returncode not in (0, LEAK), run.stdout + run.stderr


@pytest.mark.parametrize("gate", [HOOK, LINT])
def test_the_scan_never_validates_what_it_finds(
    project: Path, tmp_path: Path, gate: str
) -> None:
    # Validating sends the secret to its provider, and a BETTERLEAKS_VALIDATE
    # in the user's environment turns it on unless the flags say no. A stub
    # shows the flags, so a regression here sends nothing.
    stub = tmp_path / "bin" / "betterleaks"
    stub.parent.mkdir()
    stub.write_text(
        '#!/bin/sh\n[ "$1" = version ] && echo 2.0.3 && exit\nprintf "%s\\n" "$@"\n'
    )
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"}
    run = run_gate(project, gate, env)
    assert run.returncode == 0, run.stdout + run.stderr
    assert {"--validate=false", "--analyze=false"} <= set(run.stdout.splitlines())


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


@pytest.mark.parametrize("gate", [HOOK, LINT])
def test_a_betterleaks_older_than_v2_fails_naming_the_fix(
    project: Path, tmp_path: Path, gate: str
) -> None:
    # A devcontainer not rebuilt since the move to v2: v1 would reject v2's
    # flags with a usage dump, or, given the config alone, misread it.
    stub = tmp_path / "bin" / "betterleaks"
    stub.parent.mkdir()
    stub.write_text("#!/bin/sh\necho 1.10.1\n")
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"}
    run = run_gate(project, gate, env)
    assert run.returncode == 1, run.stdout + run.stderr
    assert "'1.10.1', not 2.x" in run.stderr
    assert "Rebuild the devcontainer" in run.stderr
