"""Run the rendered .githooks/pre-push on stdin lines git would send - which pushes run the checks."""

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.rendering import Rendered

# Stands in for scripts/lint and scripts/test: logs that it ran.
STUB = """#!/bin/sh
echo "$0" >> "$STUB_LOG"
"""

# A commit's SHA in a SHA-1 and a SHA-256 repository, and the all-zero SHA git
# sends for a deletion in each.
SHAS = {"sha1": "a" * 40, "sha256": "a" * 64}
DELETIONS = {"sha1": "0" * 40, "sha256": "0" * 64}


def pre_push(
    rendered: Rendered, tmp_path: Path, stdin: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """The hook's run in a repository whose checks are stubs, and the stubs that ran."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    subprocess.run(["git", "init", "--quiet"], cwd=repo, check=True)
    hook = repo / "pre-push"
    shutil.copy(rendered() / ".githooks/pre-push", hook)
    for name in ("lint", "test"):
        stub = repo / "scripts" / name
        stub.write_text(STUB)
        stub.chmod(0o755)
    log = tmp_path / "stub.log"
    log.touch()
    result = subprocess.run(
        [str(hook), "origin", "https://example.com/repo.git"],
        cwd=repo,
        input=stdin,
        env={"PATH": "/usr/bin:/bin", "STUB_LOG": str(log)},
        capture_output=True,
        text=True,
        check=False,
    )
    ran = [Path(line).name for line in log.read_text().splitlines()]
    return result, ran


@pytest.mark.parametrize("hash_type", SHAS)
def test_a_branch_deletion_skips_the_checks(
    rendered: Rendered, tmp_path: Path, hash_type: str
) -> None:
    zero = DELETIONS[hash_type]
    line = f"(delete) {zero} refs/heads/feature {SHAS[hash_type]}\n"
    result, ran = pre_push(rendered, tmp_path, line)
    assert result.returncode == 0, result.stderr
    assert ran == []


@pytest.mark.parametrize("hash_type", SHAS)
def test_a_branch_push_runs_the_checks(
    rendered: Rendered, tmp_path: Path, hash_type: str
) -> None:
    sha = SHAS[hash_type]
    zero = DELETIONS[hash_type]
    # Beside a deletion: one pushed branch is enough to run them.
    stdin = (
        f"(delete) {zero} refs/heads/old {sha}\n"
        f"refs/heads/feature {sha} refs/heads/feature {zero}\n"
    )
    result, ran = pre_push(rendered, tmp_path, stdin)
    assert result.returncode == 0, result.stderr
    assert ran == ["lint", "test"]


def test_a_tag_push_skips_the_checks(rendered: Rendered, tmp_path: Path) -> None:
    sha = SHAS["sha1"]
    line = f"refs/tags/v1 {sha} refs/tags/v1 {DELETIONS['sha1']}\n"
    result, ran = pre_push(rendered, tmp_path, line)
    assert result.returncode == 0, result.stderr
    assert ran == []
