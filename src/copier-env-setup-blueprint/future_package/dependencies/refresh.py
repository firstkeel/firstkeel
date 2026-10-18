# Refresh cached_versions.json - the snapshot the `version_source: cached`
# answer renders from. Never runs during `copier copy` / `copier update`: run
# it by hand with scripts/update_cached_versions whenever the snapshot should
# move, review the diff, and commit it with the template.
#
# Covers every package any set in package_sets.toml names, and drops the ones
# no set names any more.

import argparse
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

from future_package.dependencies.catalog import (
    CACHED_VERSIONS_FILE,
    PACKAGE_SETS_FILE,
    REFRESH_COMMAND,
    Ecosystem,
    Versions,
    dump_cached_versions,
    latest_versions,
    load_cached_versions,
    load_catalog,
)


def _changes(old: Versions, new: Versions) -> Iterator[str]:
    for ecosystem in Ecosystem:
        before, after = old[ecosystem], new[ecosystem]
        for name in sorted(before.keys() | after.keys()):
            was, now = before.get(name), after.get(name)
            if was == now:
                continue
            if was is None:
                yield f"+ {ecosystem} {name} {now}"
            elif now is None:
                yield f"- {ecosystem} {name} {was}"
            else:
                yield f"~ {ecosystem} {name} {was} -> {now}"


def main(
    argv: Sequence[str] | None = None,
    *,
    package_sets: Path = PACKAGE_SETS_FILE,
    cached_versions: Path = CACHED_VERSIONS_FILE,
) -> int:
    """
    Look every catalogued package up and rewrite the cache with the results.

    Returns:
        int: The exit status - 1 when `--check` finds the cache out of date.
    """
    parser = argparse.ArgumentParser(
        prog=REFRESH_COMMAND,
        description="Update cached_versions.json to the newest releases on PyPI and npm.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="only report what would change; exit 1 if anything would",
    )
    args = parser.parse_args(argv)

    old = (
        load_cached_versions(cached_versions)
        if cached_versions.exists()
        else {ecosystem: {} for ecosystem in Ecosystem}
    )
    new = latest_versions(load_catalog(package_sets).names())
    changes = list(_changes(old, new))
    for change in changes:
        sys.stdout.write(f"{change}\n")
    if not changes:
        sys.stdout.write(f"{cached_versions.name} is up to date.\n")
        return 0
    if args.check:
        sys.stdout.write(f"{cached_versions.name} is out of date.\n")
        return 1
    dump_cached_versions(new, cached_versions)
    sys.stdout.write(f"Updated {cached_versions.name} - review and commit the diff.\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
