# Refresh cached_actions.json - the snapshot the `version_source: cached`
# answer renders the workflows' `uses:` lines from. Never runs during
# `copier copy` / `copier update`: run it by hand with
# scripts/update_cached_versions whenever the snapshot should move, review the
# diff, and commit it with the template.
#
# Covers every action in actions.toml - a new tag and commit SHA for each -
# and drops the ones it no longer lists.

import argparse
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

from future_package.github.actions.catalog import (
    ACTIONS_FILE,
    CACHED_ACTIONS_FILE,
    REFRESH_COMMAND,
    Pin,
    Pins,
    dump_cached_actions,
    latest_pins,
    load_actions,
    load_cached_actions,
)


def _spell(pin: Pin) -> str:
    return f"{pin.repository}@{pin.sha} ({pin.tag})"


def _changes(old: Pins, new: Pins) -> Iterator[str]:
    for key in sorted(old.keys() | new.keys()):
        was, now = old.get(key), new.get(key)
        if was == now:
            continue
        match was, now:
            case None, Pin():
                yield f"+ {key} {_spell(now)}"
            case Pin(), None:
                yield f"- {key} {_spell(was)}"
            # No fall-through: `was == now` above already skipped None, None.
            case Pin(), Pin():  # pragma: no branch
                yield f"~ {key} {_spell(was)} -> {_spell(now)}"


def main(
    argv: Sequence[str] | None = None,
    *,
    actions: Path = ACTIONS_FILE,
    cached_actions: Path = CACHED_ACTIONS_FILE,
) -> int:
    """
    Look every catalogued action up and rewrite the cache with the results.

    Returns:
        int: The exit status - 1 when `--check` finds the cache out of date.
    """
    parser = argparse.ArgumentParser(
        prog=REFRESH_COMMAND,
        description="Update cached_actions.json to the newest tags and commits.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="only report what would change; exit 1 if anything would",
    )
    args = parser.parse_args(argv)

    old = load_cached_actions(cached_actions) if cached_actions.exists() else {}
    new = latest_pins(load_actions(actions))
    changes = list(_changes(old, new))
    for change in changes:
        sys.stdout.write(f"{change}\n")
    if not changes:
        sys.stdout.write(f"{cached_actions.name} is up to date.\n")
        return 0
    if args.check:
        sys.stdout.write(f"{cached_actions.name} is out of date.\n")
        return 1
    dump_cached_actions(new, cached_actions)
    sys.stdout.write(f"Updated {cached_actions.name} - review and commit the diff.\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
