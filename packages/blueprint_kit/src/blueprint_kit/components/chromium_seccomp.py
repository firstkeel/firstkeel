# Chromium's seccomp profile - .devcontainer/chromium-seccomp.json in a
# project that chooses Playwright, which its service image is started with to
# run Chromium sandboxed (its default; CHROMIUM_SANDBOX=0 turns it off).
#
# A seccomp profile lists the system calls a container may make. Docker's
# default one refuses those that create user namespaces - and Chromium builds
# its sandbox out of user namespaces. So the profile is Docker's own default,
# with exactly one rule added that allows them: clone, setns and unshare.
# Nothing else is loosened.
#
# A snapshot, not a hand-edited file: scripts/update_cached_versions rebuilds
# it from the default Docker publishes (moby/profiles), so it moves with the
# system calls new kernels and glibc releases bring - the reason not to use
# Playwright's own profile, unchanged since 2021. `--check` only reports
# whether it is out of date. `--template` names the template directory whose
# profile it rebuilds: the package doesn't know where a template lives.

import argparse
import json
import shlex
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final
from urllib.error import HTTPError
from urllib.request import urlopen

from blueprint_kit.pins.catalog import REFRESH_COMMAND

DOCKER_DEFAULT_URL: Final = (
    "https://raw.githubusercontent.com/moby/profiles/main/seccomp/default.json"
)
TIMEOUT_SECONDS: Final = 15
# prettier's default line width - its JSON layout depends on it.
PRINT_WIDTH: Final = 80
# Relative to the template directory. Gated on Playwright, so the name is a
# Jinja expression.
PROFILE_PATH: Final = (
    Path(".devcontainer")
    / "{% if 'playwright' in components %}chromium-seccomp.json{% endif %}"
)

# The one rule this profile adds. Its comment shows up in the JSON, saying
# what it is for.
USER_NAMESPACES: Final[Mapping[str, Any]] = {
    "names": ["clone", "setns", "unshare"],
    "action": "SCMP_ACT_ALLOW",
    "comment": "Chromium's sandbox: create and enter user namespaces",
}


class SeccompProfileError(ValueError):
    """Docker's default profile isn't shaped as expected."""


def chromium_profile(docker_default: Mapping[str, Any]) -> dict[str, Any]:
    """
    Turn Docker's default seccomp profile into Chromium's.

    Returns:
        dict[str, Any]: Docker's profile, its rules in their order, with
            USER_NAMESPACES appended.

    Raises:
        SeccompProfileError: If it isn't a deny-by-default profile with a
            list of rules - allowing three calls more to anything else would
            not be the same profile.
    """
    syscalls = docker_default.get("syscalls")
    if docker_default.get("defaultAction") != "SCMP_ACT_ERRNO" or not isinstance(
        syscalls, list
    ):
        raise SeccompProfileError(
            "expected a profile that denies by default (SCMP_ACT_ERRNO) and "
            "lists its rules under `syscalls`"
        )
    # Already there (a profile built here before): not added twice.
    rules = [rule for rule in syscalls if rule != USER_NAMESPACES]
    return {**docker_default, "syscalls": [*rules, dict(USER_NAMESPACES)]}


def serialize(profile: Mapping[str, Any]) -> str:
    """
    Write a profile the way the generated project's prettier formats JSON.

    Returns:
        str: The JSON - every object expanded, two-space indentation, and an
            array of plain values on one line when it fits in PRINT_WIDTH.
    """
    return _format(profile, indent=0, used=0, trailing=0) + "\n"


def _format(value: Any, *, indent: int, used: int, trailing: int) -> str:
    # `used`: the columns left of the value on its line, `trailing`: the
    # comma right of it.
    inner = " " * (indent + 2)
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        entries = []
        for index, (key, item) in enumerate(value.items()):
            name = f"{json.dumps(key)}: "
            comma = "," if index < len(value) - 1 else ""
            column = indent + 2 + len(name)
            body = _format(item, indent=indent + 2, used=column, trailing=len(comma))
            entries.append(f"{inner}{name}{body}{comma}")
        return "{\n" + "\n".join(entries) + "\n" + " " * indent + "}"
    if isinstance(value, list):
        if not value:
            return "[]"
        if not any(isinstance(item, Mapping | list) for item in value):
            line = "[" + ", ".join(json.dumps(item) for item in value) + "]"
            if used + len(line) + trailing <= PRINT_WIDTH:
                return line
        items = []
        for index, item in enumerate(value):
            comma = "," if index < len(value) - 1 else ""
            body = _format(
                item, indent=indent + 2, used=indent + 2, trailing=len(comma)
            )
            items.append(f"{inner}{body}{comma}")
        return "[\n" + "\n".join(items) + "\n" + " " * indent + "]"
    return json.dumps(value)


def profile_file(template: Path) -> Path:
    """
    Find the profile in a template directory.

    Returns:
        Path: Where the template keeps Chromium's profile.
    """
    return template / PROFILE_PATH


def fetch_docker_default(url: str = DOCKER_DEFAULT_URL) -> Any:
    """
    Download Docker's default seccomp profile.

    Returns:
        Any: The parsed JSON.
    """
    try:
        with urlopen(url, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - https
            return json.loads(response.read())
    except HTTPError as error:
        error.close()
        raise


def main(argv: Sequence[str] | None = None) -> int:
    """
    Rebuild the template's profile from Docker's current default.

    Returns:
        int: The exit status - 1 when `--check` finds the profile out of date.
            A missing profile exits 2 through argparse: a wrong `--template`
            would otherwise write a new file where no template reads it.
    """
    parser = argparse.ArgumentParser(
        prog=REFRESH_COMMAND,
        description="Rebuild Chromium's seccomp profile from Docker's default.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="only report whether it would change; exit 1 if it would",
    )
    parser.add_argument(
        "--template",
        type=Path,
        required=True,
        help="the template directory, e.g. templates/copier-env-setup-blueprint",
    )
    args = parser.parse_args(argv)
    target = profile_file(args.template)
    if not target.is_file():
        parser.error(
            f"{target} not found - --template must name the template directory "
            f"that holds {PROFILE_PATH}. If the profile was deleted, restore it "
            f"with `git checkout -- {shlex.quote(str(target))}`."
        )

    text = serialize(chromium_profile(fetch_docker_default()))
    name = target.name.removeprefix("{% if 'playwright' in components %}")
    name = name.removesuffix("{% endif %}")
    if target.read_text(encoding="utf-8") == text:
        sys.stdout.write(f"{name} is up to date.\n")
        return 0
    if args.check:
        sys.stdout.write(f"{name} is out of date.\n")
        return 1
    target.write_text(text, encoding="utf-8")
    sys.stdout.write(f"Updated {name} - review and commit the diff.\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
