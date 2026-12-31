"""
The missing-commands log: the bash hook that writes it, the script that ranks it.

The hook runs in a real bash. The script is loaded and its main() called in this
process, so the 100% coverage gate counts it - a subprocess would be invisible to it.
"""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / ".devcontainer/missing-commands.bash"
SCRIPT = ROOT / "scripts/missing_commands"
BASH = shutil.which("bash") or "/bin/bash"

# The wrappers log only without root - the image build runs as root.
not_root = pytest.mark.skipif(os.geteuid() == 0, reason="needs a non-root user")


def load_script() -> ModuleType:
    # No .py suffix, so `import` can't find it.
    loader = SourceFileLoader("missing_commands", str(SCRIPT))
    module = ModuleType(loader.name)
    loader.exec_module(module)
    return module


missing_commands = load_script()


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
    with log.open("a") as file:
        for ts, kind, name, by in events:
            file.write(json.dumps({"ts": ts, "kind": kind, "name": name, "by": by}))
            file.write("\n")


@dataclass
class Result:
    exit_code: str | int | None
    stdout: str
    stderr: str


@dataclass
class Image:
    """What the image has installed - empty until a test adds to it."""

    path: Path
    dpkg_info: Path

    def command(self, name: str) -> None:
        executable(self.path / name, "#!/bin/sh\n")

    def package(self, list_file: str) -> None:
        (self.dpkg_info / list_file).write_text("")


@pytest.fixture
def image(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Image:
    # Not this machine's: what it has installed would decide what is shown.
    image = Image(tmp_path / "image-bin", tmp_path / "dpkg-info")
    image.path.mkdir()
    image.dpkg_info.mkdir()
    monkeypatch.setenv("PATH", str(image.path))
    monkeypatch.setattr(missing_commands, "DPKG_INFO", image.dpkg_info)
    return image


Run = Callable[..., Result]


@pytest.fixture
def run(
    image: Image,
    log: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Run:
    """
    `scripts/missing_commands *arguments`, with MISSING_COMMANDS_LOG set to log.

    A keyword sets that environment variable; None unsets it.
    """
    monkeypatch.setenv("MISSING_COMMANDS_LOG", str(log))
    monkeypatch.delenv("MISSING_COMMANDS_THRESHOLD", raising=False)

    def run(*arguments: str, **environment: str | None) -> Result:
        for name, value in environment.items():
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)
        monkeypatch.setattr("sys.argv", ["missing_commands", *arguments])
        try:
            missing_commands.main()
        except SystemExit as stop:
            exit_code = stop.code
        else:
            exit_code = 0
        stdout, stderr = capsys.readouterr()
        return Result(exit_code, stdout, stderr)

    return run


DAY1, DAY2, DAY3 = (
    "2026-11-01T09:00:00Z",
    "2026-11-02T09:00:00Z",
    "2026-11-03T09:00:00Z",
)


def test_the_report_ranks_by_days_not_times(log: Path, run: Run) -> None:
    write_log(
        log,
        *[(DAY1, "not-found", "loop-tool", "claude")] * 10,
        (DAY1, "not-found", "daily-tool", "claude"),
        (DAY2, "not-found", "daily-tool", "other"),
        (DAY3, "not-found", "daily-tool", "claude"),
        (DAY2, "root", "chown", "codex"),
    )
    result = run()
    assert result.exit_code == 0, result.stderr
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
    log: Path, image: Image, run: Run
) -> None:
    write_log(
        log,
        (DAY1, "not-found", "gained-tool", "claude"),
        (DAY1, "apt", "gained-package", "claude"),
        # Multi-arch packages list their files as NAME:ARCH.list.
        (DAY1, "apt", "gained-multiarch", "claude"),
        (DAY1, "not-found", "still-missing-tool", "claude"),
        (DAY1, "apt", "still-missing-package", "claude"),
        # Root is never gained - the image has no sudo to give.
        (DAY1, "root", "chown", "claude"),
    )
    image.command("gained-tool")
    image.package("gained-package.list")
    image.package("gained-multiarch:amd64.list")
    shown = run().stdout
    assert [line.split()[4] for line in shown.splitlines()[3:-2]] == [
        "chown",
        "still-missing-package",
        "still-missing-tool",
    ]
    assert len(run("--all").stdout.splitlines()[3:-2]) == 6


def test_a_dismissed_name_counts_only_later_misses(log: Path, run: Run) -> None:
    write_log(
        log,
        (DAY1, "not-found", "strace", "claude"),
        (DAY2, "not-found", "strace", "claude"),
    )
    assert run("--dismiss", "strace").stdout == (
        "Dismissed strace: its misses so far no longer count.\n"
    )
    # The latest dismissal counts, whatever order the log holds them in.
    write_log(log, (DAY1, "dismissed", "strace", "dismiss"))
    assert run().stdout.startswith("Nothing missing")
    write_log(log, ("2099-01-01T00:00:00Z", "not-found", "strace", "claude"))
    assert run().stdout.splitlines()[3].split()[:2] == ["1", "1"]


def test_dismiss_creates_the_logs_folder(tmp_path: Path, run: Run) -> None:
    log = tmp_path / "new/missing-commands.jsonl"
    run("--dismiss", "strace", MISSING_COMMANDS_LOG=str(log))
    assert logged(log) == [("dismissed", "strace", "dismiss")]


def test_dismiss_refuses_what_the_log_could_not_hold(log: Path, run: Run) -> None:
    result = run("--dismiss", "../etc")
    assert result.exit_code == 2
    assert "isn't a command or package name" in result.stderr
    assert not log.exists()


def test_the_nudge_names_what_reached_the_threshold(log: Path, run: Run) -> None:
    write_log(
        log,
        (DAY1, "not-found", "not-a-tool", "claude"),
        (DAY2, "not-found", "not-a-tool", "claude"),
        (DAY3, "not-found", "not-a-tool", "claude"),
        (DAY1, "apt", "not-a-tool", "claude"),
        (DAY1, "not-found", "rare-tool", "claude"),
    )
    assert run("--nudge").stdout == (
        "missing_commands: missed on 3+ days: not-a-tool (3)"
        " - scripts/missing_commands for details.\n"
    )
    assert run("--nudge", MISSING_COMMANDS_THRESHOLD="1").stdout.startswith(
        "missing_commands: missed on 1+ days: not-a-tool (3), not-a-tool [apt] (1), rare-tool (1)"
    )
    assert run("--nudge", MISSING_COMMANDS_THRESHOLD="4").stdout == ""


@pytest.mark.parametrize("value", ["0", "x", "-1", "2.5"])
def test_a_bad_threshold_is_named(run: Run, value: str) -> None:
    result = run("--nudge", MISSING_COMMANDS_THRESHOLD=value)
    assert result.exit_code == 2
    assert f"not '{value}'" in result.stderr
    assert "default of 3" in result.stderr


def test_the_nudge_is_quiet_where_nothing_is_logged(run: Run) -> None:
    for result in [run("--nudge"), run("--nudge", MISSING_COMMANDS_LOG=None)]:
        assert result == Result(0, "", "")


def test_the_report_explains_a_missing_log(log: Path, run: Run) -> None:
    assert run().stdout == f"No misses logged yet - {log} doesn't exist.\n"
    result = run(MISSING_COMMANDS_LOG=None)
    assert result.exit_code == 2
    assert "MISSING_COMMANDS_LOG is not set" in result.stderr


def test_malformed_lines_are_named_and_skipped(log: Path, run: Run) -> None:
    write_log(log, (DAY1, "not-found", "not-a-tool", "claude"))
    with log.open("a") as file:
        file.write(
            '{"broken\n["a list"]\n{"ts":"x","kind":"other","name":"n","by":"b"}\n'
            '{"ts":1,"kind":"apt","name":"n","by":"b"}\n'
        )
    result = run()
    assert "not-a-tool" in result.stdout
    assert "malformed line(s) 2, 3, 4, 5 of" in result.stderr


def gate(log: Path, threshold: str) -> subprocess.CompletedProcess[str]:
    """The end of a scripts/ gate, which runs the script as an executable."""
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


# The gate tests log a made-up name: its subprocess sees this machine's PATH,
# and a miss that is installed is left out.
def test_every_gate_ends_with_the_nudge(log: Path) -> None:
    write_log(log, (DAY1, "not-found", "not-a-tool", "claude"))
    result = gate(log, "1")
    assert result.returncode == 0, result.stderr
    assert [line for line in result.stdout.splitlines() if line][-2:] == [
        "missing_commands: missed on 1+ days: not-a-tool (1) - scripts/missing_commands for details.",
        "gate: all commands passed.",
    ]


@pytest.mark.parametrize("threshold", ["1", "not-a-number"])
def test_the_nudge_never_fails_a_gate(log: Path, threshold: str) -> None:
    """A reminder, never a blocker - not even when the script itself fails."""
    write_log(log, (DAY1, "not-found", "not-a-tool", "claude"))
    result = gate(log, threshold)
    assert result.returncode == 0, result.stderr
    assert result.stdout.rstrip().endswith("gate: all commands passed.")
