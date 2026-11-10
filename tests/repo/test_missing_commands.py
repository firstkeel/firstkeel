"""The missing-commands log: the bash hook that writes it, the script that ranks it."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.paths import ROOT, TEMPLATE

HOOK = ROOT / ".devcontainer/missing-commands.bash"
SCRIPT = ROOT / "scripts/missing_commands"
BASH = shutil.which("bash") or "/bin/bash"
DPKG_INFO = Path("/var/lib/dpkg/info")

# The wrappers log only without root - the image build runs as root.
not_root = pytest.mark.skipif(os.geteuid() == 0, reason="needs a non-root user")


def executable(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(0o755)


@pytest.fixture
def bin_dir(tmp_path: Path) -> Path:
    """The only folder on PATH: stand-ins for apt-get and sudo, nothing else."""
    path = tmp_path / "bin"
    path.mkdir()
    executable(
        path / "apt-get", "#!/bin/sh\necho 'E: lock: Permission denied' >&2\nexit 100\n"
    )
    executable(path / "sudo", "#!/bin/sh\necho 'sudo: no new privileges' >&2\nexit 1\n")
    return path


@pytest.fixture
def log(tmp_path: Path) -> Path:
    path = tmp_path / "cache/missing-commands.jsonl"
    path.parent.mkdir()
    return path


def bash(
    command: str, bin_dir: Path, log: Path | None, **extra: str
) -> subprocess.CompletedProcess[str]:
    """Run command in a non-interactive bash that loads the hook - as an agent's."""
    env = {"PATH": str(bin_dir), "BASH_ENV": str(HOOK), **extra}
    if log is not None:
        env["MISSING_COMMANDS_LOG"] = str(log)
    return subprocess.run(
        [BASH, "-c", command], env=env, capture_output=True, text=True, check=False
    )


def logged(log: Path) -> list[tuple[str, str, str]]:
    if not log.exists():
        return []
    lines = [json.loads(line) for line in log.read_text().splitlines()]
    assert all(line["ts"].endswith("Z") and len(line["ts"]) == 20 for line in lines)
    return [(line["kind"], line["name"], line["by"]) for line in lines]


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


def test_a_missing_command_is_logged_and_still_fails(bin_dir: Path, log: Path) -> None:
    result = bash("not-a-tool --secret=hunter2", bin_dir, log)
    assert result.returncode == 127
    assert result.stderr == "bash: not-a-tool: command not found\n"
    assert logged(log) == [("not-found", "not-a-tool", "other")]
    # The name only, never the arguments.
    assert "hunter2" not in log.read_text()


@pytest.mark.parametrize(
    ("variable", "who"),
    [
        ("CLAUDECODE", "claude"),
        ("CODEX_MANAGED_BY_NPM", "codex"),
        ("OPENCODE", "opencode"),
    ],
)
def test_the_agent_that_missed_it_is_named(
    bin_dir: Path, log: Path, variable: str, who: str
) -> None:
    bash("not-a-tool", bin_dir, log, **{variable: "1"})
    assert logged(log) == [("not-found", "not-a-tool", who)]


def test_paths_and_odd_names_are_not_logged(bin_dir: Path, log: Path) -> None:
    result = bash('./not-here; "two words"; \'{"x":1}\'', bin_dir, log)
    assert result.returncode == 127
    assert logged(log) == []


def test_the_logs_folder_is_created(bin_dir: Path, tmp_path: Path) -> None:
    log = tmp_path / "new/missing-commands.jsonl"
    # mkdir is the one process the hook may start - give it one.
    executable(bin_dir / "mkdir", f'#!/bin/sh\nexec {shutil.which("mkdir")} "$@"\n')
    bash("not-a-tool", bin_dir, log)
    assert logged(log) == [("not-found", "not-a-tool", "other")]


def test_an_unwritable_log_is_named_and_the_command_still_fails(
    bin_dir: Path, tmp_path: Path
) -> None:
    log = tmp_path / "a-file"
    log.write_text("")
    result = bash("not-a-tool", bin_dir, log / "missing-commands.jsonl")
    assert result.returncode == 127
    assert f"cannot append to {log}/missing-commands.jsonl" in result.stderr
    assert "unset MISSING_COMMANDS_LOG" in result.stderr


def test_nothing_is_logged_without_a_log(bin_dir: Path, tmp_path: Path) -> None:
    result = bash("not-a-tool", bin_dir, None)
    assert result.returncode == 127
    assert list(tmp_path.rglob("*.jsonl")) == []


@not_root
def test_apt_installs_log_their_packages(bin_dir: Path, log: Path) -> None:
    result = bash(
        "apt-get update; apt-get -y -o Dpkg::Options::=--force-confold install"
        " procps=2:4.0 libc6:amd64 --no-install-recommends",
        bin_dir,
        log,
    )
    # The real command still runs and fails as usual.
    assert result.returncode == 100
    assert result.stderr.count("Permission denied") == 2
    assert logged(log) == [("apt", "procps", "other"), ("apt", "libc6", "other")]


@not_root
def test_a_failing_apt_install_still_stops_a_set_e_script(
    bin_dir: Path, log: Path
) -> None:
    result = bash("set -e; apt-get install strace; echo unreachable", bin_dir, log)
    assert result.returncode == 100
    assert "unreachable" not in result.stdout


@not_root
def test_sudo_logs_what_it_was_asked_for(bin_dir: Path, log: Path) -> None:
    result = bash(
        "sudo apt-get install -y lsof; sudo -u postgres psql; sudo -E -- chown x y",
        bin_dir,
        log,
    )
    assert result.returncode == 1
    assert result.stderr.count("no new privileges") == 3
    assert logged(log) == [
        ("apt", "lsof", "other"),
        ("root", "psql", "other"),
        ("root", "chown", "other"),
    ]


@not_root
def test_a_missing_sudo_fails_like_bash_without_logging_sudo(
    bin_dir: Path, log: Path
) -> None:
    (bin_dir / "sudo").unlink()
    result = bash("sudo strace ls", bin_dir, log)
    assert result.returncode == 127
    assert result.stderr == "bash: sudo: command not found\n"
    assert logged(log) == [("root", "strace", "other")]


def write_log(log: Path, *events: tuple[str, str, str, str]) -> None:
    log.write_text(
        "".join(
            json.dumps({"ts": ts, "kind": kind, "name": name, "by": by}) + "\n"
            for ts, kind, name, by in events
        )
    )


def report(
    log: Path | None, *arguments: str, path: str = "", **extra: str
) -> subprocess.CompletedProcess[str]:
    env = {"PATH": path, **extra}
    if log is not None:
        env["MISSING_COMMANDS_LOG"] = str(log)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


DAY1, DAY2, DAY3 = (
    "2026-11-01T09:00:00Z",
    "2026-11-02T09:00:00Z",
    "2026-11-03T09:00:00Z",
)


def test_the_report_ranks_by_days_not_times(log: Path) -> None:
    write_log(
        log,
        *[(DAY1, "not-found", "loop-tool", "claude")] * 10,
        (DAY1, "not-found", "daily-tool", "claude"),
        (DAY2, "not-found", "daily-tool", "other"),
        (DAY3, "not-found", "daily-tool", "claude"),
        (DAY2, "root", "chown", "codex"),
    )
    result = report(log)
    assert result.returncode == 0, result.stderr
    rows = [line.split() for line in result.stdout.splitlines()[3:6]]
    assert rows == [
        [
            "3",
            "3",
            "2026-11-03",
            "not-found",
            "daily-tool",
            "claude",
            "2,",
            "other",
            "1",
        ],
        ["1", "10", "2026-11-01", "not-found", "loop-tool", "claude", "10"],
        ["1", "1", "2026-11-02", "root", "chown", "codex", "1"],
    ]
    assert "--dismiss NAME" in result.stdout


def test_what_the_image_has_gained_is_left_out_unless_all(
    log: Path, bin_dir: Path
) -> None:
    write_log(
        log,
        (DAY1, "not-found", "apt-get", "claude"),  # on PATH: bin_dir has it
        (DAY1, "not-found", "not-a-tool", "claude"),
    )
    shown = report(log, path=str(bin_dir)).stdout
    assert "not-a-tool" in shown
    assert "apt-get" not in shown
    assert "apt-get" in report(log, "--all", path=str(bin_dir)).stdout


@pytest.mark.skipif(not (DPKG_INFO / "dpkg.list").exists(), reason="needs dpkg")
def test_an_installed_package_is_left_out(log: Path) -> None:
    write_log(
        log,
        (DAY1, "apt", "dpkg", "claude"),
        (DAY1, "apt", "not-a-package", "claude"),
    )
    shown = report(log).stdout
    assert "not-a-package" in shown
    assert " dpkg " not in shown


def test_a_dismissed_name_counts_only_later_misses(log: Path) -> None:
    write_log(
        log,
        (DAY1, "not-found", "strace", "claude"),
        (DAY2, "not-found", "strace", "claude"),
    )
    result = report(log, "--dismiss", "strace")
    assert result.stdout == "Dismissed strace: its misses so far no longer count.\n"
    assert "Nothing missing" in report(log).stdout
    with log.open("a") as file:
        file.write(
            json.dumps(
                {
                    "ts": "2099-01-01T00:00:00Z",
                    "kind": "not-found",
                    "name": "strace",
                    "by": "claude",
                }
            )
            + "\n"
        )
    shown = report(log).stdout
    assert "strace" in shown
    assert shown.splitlines()[3].split()[:2] == ["1", "1"]


def test_dismiss_refuses_what_the_log_could_not_hold(log: Path) -> None:
    result = report(log, "--dismiss", "../etc")
    assert result.returncode == 2
    assert "isn't a command or package name" in result.stderr
    assert not log.exists()


# The nudge and gate tests log made-up names: a miss that is installed is left
# out, and a real tool such as lsof is installed on the CI runner - by apt, too.
def test_the_nudge_names_what_reached_the_threshold(log: Path) -> None:
    write_log(
        log,
        (DAY1, "not-found", "not-a-tool", "claude"),
        (DAY2, "not-found", "not-a-tool", "claude"),
        (DAY3, "not-found", "not-a-tool", "claude"),
        (DAY1, "apt", "not-a-tool", "claude"),
        (DAY1, "not-found", "rare-tool", "claude"),
    )
    assert report(log, "--nudge").stdout == (
        "missing_commands: missed on 3+ days: not-a-tool (3)"
        " - scripts/missing_commands for details.\n"
    )
    assert report(log, "--nudge", MISSING_COMMANDS_THRESHOLD="1").stdout.startswith(
        "missing_commands: missed on 1+ days: not-a-tool (3), not-a-tool [apt] (1), rare-tool (1)"
    )
    assert report(log, "--nudge", MISSING_COMMANDS_THRESHOLD="4").stdout == ""


@pytest.mark.parametrize("value", ["0", "x", "-1", "2.5"])
def test_a_bad_threshold_is_named(log: Path, value: str) -> None:
    result = report(log, "--nudge", MISSING_COMMANDS_THRESHOLD=value)
    assert result.returncode == 2
    assert f"not '{value}'" in result.stderr
    assert "default of 3" in result.stderr


def test_the_nudge_is_quiet_where_nothing_is_logged(log: Path) -> None:
    for result in [report(None, "--nudge"), report(log, "--nudge")]:
        assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_the_report_explains_a_missing_log(log: Path) -> None:
    result = report(None)
    assert result.returncode == 2
    assert "MISSING_COMMANDS_LOG is not set" in result.stderr
    assert report(log).stdout == f"No misses logged yet - {log} doesn't exist.\n"


def test_malformed_lines_are_named_and_skipped(log: Path) -> None:
    write_log(log, (DAY1, "not-found", "not-a-tool", "claude"))
    with log.open("a") as file:
        file.write(
            '{"broken\n["a list"]\n{"ts":"x","kind":"other","name":"n","by":"b"}\n'
        )
    result = report(log)
    assert "not-a-tool" in result.stdout
    assert "malformed line(s) 2, 3, 4 of" in result.stderr


def test_every_gate_ends_with_the_nudge(log: Path) -> None:
    write_log(log, (DAY1, "not-found", "not-a-tool", "claude"))
    # $0 names a script in scripts/, so lib.sh changes to the repository root.
    result = subprocess.run(
        ["sh", "-c", ". scripts/lib.sh; summary", "scripts/gate"],
        cwd=ROOT,
        env={
            **os.environ,
            "MISSING_COMMANDS_LOG": str(log),
            "MISSING_COMMANDS_THRESHOLD": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert [line for line in result.stdout.splitlines() if line][-2:] == [
        "missing_commands: missed on 1+ days: not-a-tool (1) - scripts/missing_commands for details.",
        "gate: all commands passed.",
    ]


@pytest.mark.parametrize("threshold", ["1", "not-a-number"])
def test_the_nudge_never_fails_a_gate(log: Path, threshold: str) -> None:
    """A reminder, never a blocker - not even when the script itself fails."""
    write_log(log, (DAY1, "not-found", "not-a-tool", "claude"))
    result = subprocess.run(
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
    assert result.returncode == 0, result.stderr
    assert result.stdout.rstrip().endswith("gate: all commands passed.")
