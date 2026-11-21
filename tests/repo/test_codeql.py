"""
CodeQL runs only where code scanning is available, or its upload fails.

Free on public repositories, it needs GitHub Code Security on private ones, and no
workflow expression can see that - so codeql.yml's code-scanning job asks the
code-scanning API, and `analyze` waits on its answer. The template renders the same job
(tests/template/test_repository.py holds the two equal), so its behaviour is tested
once, here, against a stand-in `gh`.
"""

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.paths import ROOT

CODEQL = ROOT / ".github/workflows/codeql.yml"
ENDPOINT = "repos/owner/repo/code-scanning/analyses?per_page=1"
# GitHub's own messages, as gh prints them: the JSON body on stdout, a summary
# on stderr.
NOT_ENABLED = (
    "Code scanning is not enabled for this repository. Please enable code scanning in "
    "the repository settings."
)
NO_GHAS = "Advanced Security must be enabled for this repository to use code scanning."
NO_ANALYSIS = "no analysis found"


def jobs() -> dict[str, Any]:
    workflow: dict[str, Any] = yaml.safe_load(CODEQL.read_text())
    return workflow["jobs"]  # type: ignore[no-any-return]


def run_check(
    tmp_path: Path, visibility: str, *, status: int = 0, message: str = ""
) -> tuple[subprocess.CompletedProcess[str], dict[str, str], list[str]]:
    """
    Run the code-scanning job's step, with a `gh` that answers as given.

    Returns:
        The run, what it wrote to GITHUB_OUTPUT, and the calls `gh` got.
    """
    (step,) = jobs()["code-scanning"]["steps"]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls"
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        f'printf \'%s\\n\' "$*" >> "{calls}"\n'
        f"[ {status} -eq 0 ] && {{ echo '[]'; exit 0; }}\n"
        f'printf \'{{"message":"%s","status":"%s"}}\' "{message}" "{status}"\n'
        f'echo "gh: {message} (HTTP {status})" >&2\n'
        "exit 1\n"
    )
    gh.chmod(0o755)
    output = tmp_path / "github_output"
    output.write_text("")
    run = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "GITHUB_OUTPUT": str(output),
            "GITHUB_REPOSITORY": "owner/repo",
            "RUNNER_TEMP": str(tmp_path),
            "VISIBILITY": visibility,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    written = dict(line.partition("=")[::2] for line in output.read_text().splitlines())
    made = calls.read_text().splitlines() if calls.exists() else []
    return run, written, made


def test_analyze_waits_for_the_code_scanning_check() -> None:
    check = jobs()["code-scanning"]
    assert check["permissions"] == {"security-events": "read"}
    (step,) = check["steps"]
    assert step["env"]["VISIBILITY"] == "${{ github.event.repository.visibility }}"
    analyze = jobs()["analyze"]
    assert analyze["needs"] == "code-scanning"
    assert analyze["if"] == "needs.code-scanning.outputs.available == 'true'"


def test_a_public_repository_runs_codeql_without_asking(tmp_path: Path) -> None:
    # No call: an API outage can't fail a public repository's run.
    run, written, calls = run_check(tmp_path, "public", status=500, message="down")
    assert run.returncode == 0, run.stdout + run.stderr
    assert written == {"available": "true"}
    assert calls == []


@pytest.mark.parametrize(
    ("status", "message"),
    [(0, ""), (404, NO_ANALYSIS)],
    ids=["analyses", "before-the-first-upload"],
)
def test_a_private_repository_with_code_scanning_runs_codeql(
    tmp_path: Path, status: int, message: str
) -> None:
    run, written, calls = run_check(tmp_path, "private", status=status, message=message)
    assert run.returncode == 0, run.stdout + run.stderr
    assert written == {"available": "true"}
    assert calls == [f"api {ENDPOINT}"]
    assert "::notice" not in run.stdout


@pytest.mark.parametrize("visibility", ["private", "internal"])
@pytest.mark.parametrize("message", [NOT_ENABLED, NO_GHAS], ids=["current", "older"])
def test_a_repository_without_code_scanning_skips_codeql_with_a_notice(
    tmp_path: Path, visibility: str, message: str
) -> None:
    run, written, calls = run_check(tmp_path, visibility, status=403, message=message)
    assert run.returncode == 0, run.stdout + run.stderr
    assert written == {"available": "false"}
    assert calls == [f"api {ENDPOINT}"]
    # The skip names its cause and both ways to turn CodeQL on.
    assert "::notice title=CodeQL skipped::" in run.stdout
    assert "GitHub Code Security" in run.stdout
    assert "make the repository public" in run.stdout


@pytest.mark.parametrize(
    ("status", "message"),
    [(403, "API rate limit exceeded for installation."), (500, "Server Error")],
    ids=["rate-limited", "server-error"],
)
def test_any_other_answer_fails_loudly(
    tmp_path: Path, status: int, message: str
) -> None:
    # A skip must have its reason: an answer it can't read is not one.
    run, written, _ = run_check(tmp_path, "private", status=status, message=message)
    assert run.returncode == 1, run.stdout + run.stderr
    assert "available" not in written
    assert "::error title=CodeQL::" in run.stdout
    assert message in run.stdout
