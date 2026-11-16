"""Executable bits as git records them - what copier renders and setup_git restores."""

import subprocess
from typing import Final

from blueprint_kit.executables import (
    EXECUTABLES_FILE,
    UPDATE_COMMAND,
    load_executables,
)
from blueprint_refresh.executables import git_executables
from tests.paths import ROOT, TEMPLATE

# Files whose mode and first line disagree on purpose, with the reason.
INTENDED: Final[dict[str, str]] = {}


def test_executable_files_start_with_a_shebang() -> None:
    # The mode git records, not the disk's: on a core.filemode=false checkout
    # (WSL, see AGENTS.md) chmod +x never reaches the commit.
    index = subprocess.run(
        ["git", "-c", "core.quotePath=false", "ls-files", "--stage", "-z"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    unexpected = []
    for entry in filter(None, index.split("\0")):
        info, path = entry.split("\t", 1)
        mode = info.split()[0]
        if mode not in {"100644", "100755"} or path in INTENDED:
            continue
        with (ROOT / path).open("rb") as file:
            shebang = file.read(2) == b"#!"
        if shebang != (mode == "100755"):
            unexpected.append(f"{mode} {path}")
    assert not unexpected, (
        "these files' mode in git doesn't match their first line - usually a "
        "script with a shebang is 100755 and anything else 100644. It may be a "
        "slip or on purpose, so ask before changing a mode. A slip: "
        "`git update-index --chmod=+x|-x <file>`. On purpose: add the file to "
        "INTENDED in this test with the reason. " + ", ".join(unexpected)
    )


def test_the_executables_list_matches_git() -> None:
    # What scripts/setup_git marks executable in a generated project's first
    # commit - see docs/architecture/layout.md.
    assert load_executables() == git_executables(TEMPLATE), (
        f"{EXECUTABLES_FILE.name} doesn't list the template's 100755 files in "
        f"git - check that each mode is intended, then run {UPDATE_COMMAND}."
    )
