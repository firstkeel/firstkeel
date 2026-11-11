"""
This repository's copies of the missing-commands hook and script, and its gates.

Their behaviour is tested by the template's own
tests/test_missing_commands.py, which [tool.pytest] testpaths runs here too:
the copies are the template's, byte for byte.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.paths import ROOT, TEMPLATE


def test_the_template_ships_the_playgrounds_copies() -> None:
    for path in [".devcontainer/missing-commands.bash", "scripts/missing_commands"]:
        assert (TEMPLATE / path).read_bytes() == (ROOT / path).read_bytes(), path
    # Recorded as executable in git, not only on disk - see AGENTS.md (WSL).
    index = subprocess.run(
        [
            "git",
            "ls-files",
            "-s",
            "scripts/missing_commands",
            f"{TEMPLATE.relative_to(ROOT)}/scripts/missing_commands",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert len(index) == 2
    assert all(line.startswith("100755 ") for line in index)


def gate(tmp_path: Path, threshold: str) -> subprocess.CompletedProcess[str]:
    """The end of one of this repository's scripts/ gates."""
    log = tmp_path / "missing-commands.jsonl"
    # A made-up name: a miss that is installed is left out.
    log.write_text(
        json.dumps(
            {
                "ts": "2026-11-01T09:00:00Z",
                "kind": "not-found",
                "name": "not-a-tool",
                "by": "claude",
            }
        )
        + "\n"
    )
    # $0 names a script in scripts/, so lib.sh changes to the repository root.
    return subprocess.run(
        ["sh", "-c", ". scripts/lib.sh; summary", "scripts/gate"],
        cwd=ROOT,
        env={
            **os.environ,
            "MISSING_COMMANDS_LOG": str(log),
            "MISSING_COMMANDS_THRESHOLD": threshold,
        },
        capture_output=True,
        text=True,
        check=False,
    )


def test_every_gate_ends_with_the_nudge(tmp_path: Path) -> None:
    result = gate(tmp_path, "1")
    assert result.returncode == 0, result.stderr
    assert [line for line in result.stdout.splitlines() if line][-2:] == [
        "missing_commands: missed on 1+ days: not-a-tool (1) - scripts/missing_commands for details.",
        "gate: all commands passed.",
    ]


@pytest.mark.parametrize("threshold", ["1", "not-a-number"])
def test_the_nudge_never_fails_a_gate(tmp_path: Path, threshold: str) -> None:
    """A reminder, never a blocker - not even when the script itself fails."""
    result = gate(tmp_path, threshold)
    assert result.returncode == 0, result.stderr
    assert result.stdout.rstrip().endswith("gate: all commands passed.")
