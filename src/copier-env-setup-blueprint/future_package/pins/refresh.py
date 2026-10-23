# Refresh pins.toml - the snapshot copier renders every version, tag, digest
# and commit SHA from. Never runs during `copier copy` / `copier update`: run
# it by hand with scripts/update_cached_versions whenever the snapshot should
# move, review the diff, and commit it with the template.
#
# Moves every pin along its track, from the registry its table names, and
# keeps [pypi] / [npm] in step with package_sets.toml: a package a set names
# gets a pin, a pin no set names is dropped.
#
# Only `version` and `digest` change, edited in place as text - comments,
# order and everything else stay as written, the way Renovate edits a file.

import argparse
import re
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from future_package.dependencies.catalog import (
    DATASOURCES,
    PACKAGE_SETS_FILE,
    Ecosystem,
    load_catalog,
)
from future_package.pins.catalog import (
    PINS_FILE,
    REFRESH_COMMAND,
    Datasource,
    Pin,
    Pins,
    PinsError,
    parse_pins,
    settled,
)
from future_package.pins.datasources import docker, github_tags, packages

# Registry lookups are network-bound, so they run side by side - one round
# trip of latency instead of one per pin.
MAX_LOOKUP_WORKERS = 8

# Each registry's lookups. Lambdas, not the functions themselves, so tests
# can swap the datasource modules' attributes out.
#   newest    the newest stable release, for a pin without a track
#   matching  the newest version a track matches
#   digest    what a version points at - for registries that have one
#   ref       make sure a floating ref exists - for registries that float
_NEWEST: Mapping[Datasource, Callable[[str], str]] = {
    Datasource.PYPI: lambda package: packages.get_latest_pypi_version(package),
    Datasource.NPM: lambda package: packages.get_latest_npm_version(package),
}
_MATCHING: Mapping[Datasource, Callable[[str, str], str]] = {
    Datasource.DOCKER: lambda package, track: docker.get_latest_tag(package, track),
    Datasource.GITHUB_TAGS: lambda package, track: github_tags.get_latest_tag(
        package, track
    ),
    Datasource.PYPI: lambda package, track: packages.get_matching_pypi_version(
        package, track
    ),
    Datasource.NPM: lambda package, track: packages.get_matching_npm_version(
        package, track
    ),
}
_DIGEST: Mapping[Datasource, Callable[[str, str], str]] = {
    Datasource.DOCKER: lambda package, tag: docker.get_latest_digest(package, tag),
    Datasource.GITHUB_TAGS: lambda package, tag: github_tags.get_commit(package, tag),
}
_REF: Mapping[Datasource, Callable[[str, str], object]] = {
    # A HEAD of the manifest: it fails when the tag doesn't exist.
    Datasource.DOCKER: lambda package, ref: docker.get_latest_digest(package, ref),
    Datasource.GITHUB_TAGS: lambda package, ref: github_tags.require_ref(package, ref),
}


# --- lookups ------------------------------------------------------------------


def _latest_version(pin: Pin) -> str:
    if pin.held:
        if pin.version is None:
            raise PinsError(
                f"{pin.datasource}.{pin.key}: `track = false` holds a version - "
                "give it one"
            )
        return pin.version
    if pin.track is None:
        return _NEWEST[pin.datasource](pin.package)
    return _MATCHING[pin.datasource](pin.package, pin.track.pattern)


def refreshed(pin: Pin) -> Pin:
    """
    Look up where a pin stands now.

    Also makes sure its floating ref exists, so pins.toml never holds a pin
    `docker_image_lock: latest` or `github_action_lock: major` can't render.

    Returns:
        Pin: The pin at its track's newest version, with that version's digest.
    """
    version = _latest_version(pin)
    digest = _DIGEST.get(pin.datasource)
    if pin.floating is not None:
        _REF[pin.datasource](pin.package, pin.floating_ref(version))
    return replace(
        pin,
        version=version,
        digest=digest(pin.package, version) if digest else None,
    )


def latest_pins(wanted: Pins) -> Pins:
    """
    Look up where every wanted pin stands now, on its registry.

    All lookups run concurrently; the first failure aborts the lot.

    Returns:
        Pins: The wanted pins, refreshed.
    """
    jobs = [pin for entries in wanted.values() for pin in entries.values()]
    latest: Pins = {datasource: {} for datasource in Datasource}
    if not jobs:
        return latest
    with ThreadPoolExecutor(max_workers=min(MAX_LOOKUP_WORKERS, len(jobs))) as pool:
        for pin in pool.map(refreshed, jobs):
            latest[pin.datasource][pin.key] = pin
    return latest


def in_step(current: Pins, names: Mapping[Ecosystem, set[str]]) -> Pins:
    """
    List the pins a refresh covers: pins.toml's, with [pypi] and [npm] in step.

    Returns:
        Pins: Every pin, minus the packages no set names, plus a new pin -
            without a version - for each one a set names that has none.
    """
    wanted = {datasource: dict(entries) for datasource, entries in current.items()}
    for ecosystem, datasource in DATASOURCES.items():
        entries = wanted[datasource]
        for key in entries.keys() - names[ecosystem]:
            del entries[key]
        for key in names[ecosystem] - entries.keys():
            entries[key] = Pin(datasource, key, key, None, False, None, None, None)
    return wanted


# --- reporting ----------------------------------------------------------------


# How each registry's own tooling would spell a pin.
_SPELLING: Mapping[Datasource, str] = {
    Datasource.DOCKER: "{package}:{version}@{digest}",
    Datasource.GITHUB_TAGS: "{package}@{digest} ({version})",
    Datasource.PYPI: "{package}=={version}",
    Datasource.NPM: "{package}@{version}",
}


def _spell(pin: Pin) -> str:
    return _SPELLING[pin.datasource].format(
        package=pin.package, version=pin.version, digest=pin.digest
    )


def _changes(old: Pins, new: Pins) -> Iterator[str]:
    for datasource in Datasource:
        before, after = old[datasource], new[datasource]
        for key in sorted(before.keys() | after.keys()):
            was, now = before.get(key), after.get(key)
            if was == now:
                continue
            where = f"{datasource} {key}"
            match was, now:
                case Pin(), None:
                    yield f"- {where} {_spell(was)}"
                # A pin added by hand, without a version yet, is new too.
                case None | Pin(version=None), Pin():
                    yield f"+ {where} {_spell(now)}"
                # No fall-through: `was == now` above already skipped None, None.
                case Pin(), Pin():  # pragma: no branch
                    yield f"~ {where} {_spell(was)} -> {_spell(now)}"


# --- rewriting ----------------------------------------------------------------

# A table header: `[docker.uv]`, `[pypi]` - never an array of tables.
_HEADER = re.compile(r"\s*\[(?P<path>[^\[\]]+)\]\s*(?:#.*)?")
_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
# The key a one-line pin under [pypi] / [npm] starts with.
_ENTRY_KEY = re.compile(r'\s*(?P<key>[A-Za-z0-9_-]+|"[^"]*")\s*=')
# A one-line pin under [pypi] / [npm]: `key = { ... }`, maybe a comment.
_INLINE = r"(?P<key>{key})\s*=\s*\{{(?P<inner>[^{{}}]*)\}}(?P<rest>\s*(?:#.*)?)"
# A field's string value, either quote - the edit keeps the one it finds.
_VALUE = r"""(?P<quote>["'])[^"'\n]*(?P=quote)"""
# A field on a line of its own: `version = "1.0"`, maybe a comment.
_FIELD = r"(?P<lead>\s*{field}\s*=\s*)" + _VALUE + r"(?P<rest>\s*(?:#.*)?)"


def _spell_key(key: str) -> str:
    return key if _BARE_KEY.fullmatch(key) else f'"{key}"'


def _block(lines: list[str], path: str) -> tuple[int, int] | None:
    """
    Find a table in pins.toml's lines.

    Returns:
        tuple[int, int] | None: The index of its header, and the index just
            after its last `key = value` line - the comments and blank lines
            that follow belong to the next table. None if there's no such
            table.
    """
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if (header := _HEADER.fullmatch(line)) and header["path"].strip() == path
        ),
        None,
    )
    if start is None:
        return None
    end = start + 1
    for index in range(start + 1, len(lines)):
        line = lines[index].strip()
        if _HEADER.fullmatch(line):
            break
        if line and not line.startswith("#"):
            end = index + 1
    return start, end


def _edit_inline(
    lines: list[str], pin: Pin, edit: Callable[[int, re.Match[str]], None]
) -> bool:
    block = _block(lines, pin.datasource)
    if block is None:
        return False
    entry = re.compile(_INLINE.format(key=re.escape(_spell_key(pin.key))))
    for index in range(block[0] + 1, block[1]):
        if found := entry.fullmatch(lines[index]):
            edit(index, found)
            return True
    return False


def _set_fields(lines: list[str], pin: Pin, values: Mapping[str, str]) -> None:
    def set_inline(index: int, found: re.Match[str]) -> None:
        inner = found["inner"].strip()
        for field, value in values.items():
            # Safe as a replacement template: a version or digest never holds
            # a backslash (the datasources' and the catalog's shapes).
            inner, replaced = re.subn(
                rf"(?<![\w-]){field}\s*=\s*{_VALUE}",
                rf"{field} = \g<quote>{value}\g<quote>",
                inner,
            )
            if not replaced:
                inner = (
                    f'{inner}, {field} = "{value}"' if inner else f'{field} = "{value}"'
                )
        lines[index] = f"{found['key']} = {{ {inner} }}{found['rest']}"

    if _edit_inline(lines, pin, set_inline):
        return
    block = _block(lines, f"{pin.datasource}.{_spell_key(pin.key)}")
    if block is None:
        raise PinsError(f"can't find {pin.datasource}.{pin.key} to update it")
    end = block[1]
    for field, value in values.items():
        line = re.compile(_FIELD.format(field=field))
        for index in range(block[0] + 1, end):
            if found := line.fullmatch(lines[index]):
                quote = found["quote"]
                lines[index] = f"{found['lead']}{quote}{value}{quote}{found['rest']}"
                break
        else:
            lines.insert(end, f'{field} = "{value}"')
            end += 1


def _add(lines: list[str], pin: Pin) -> None:
    version, _ = settled(pin)
    entry = f'{_spell_key(pin.key)} = {{ version = "{version}" }}'
    block = _block(lines, pin.datasource)
    if block is None:
        lines.extend(["", f"[{pin.datasource}]", entry])
        return
    start, end = block
    # Sorted: before the first pin whose key comes after it.
    after = (
        index
        for index in range(start + 1, end)
        if (key := _ENTRY_KEY.match(lines[index])) and key["key"].strip('"') > pin.key
    )
    lines.insert(next(after, end), entry)


def _remove(lines: list[str], pin: Pin) -> None:
    def delete(index: int, _: re.Match[str]) -> None:
        del lines[index]

    if not _edit_inline(lines, pin, delete):
        raise PinsError(
            f"no package set names {pin.datasource}.{pin.key} any more - "
            "remove it from pins.toml by hand"
        )


def rewrite(text: str, old: Pins, new: Pins) -> str:
    """
    Edit pins.toml's text from the old pins to the new ones.

    Returns:
        str: The text, with only the pins that changed edited.

    Raises:
        PinsError: If a pin isn't laid out the way pins.toml's header asks,
            so the edit wouldn't come out as exactly the new pins - nothing
            is written then.
    """
    lines = text.splitlines()
    for datasource in Datasource:
        before, after = old[datasource], new[datasource]
        for key in sorted(before.keys() - after.keys()):
            _remove(lines, before[key])
        for key, pin in sorted(after.items()):
            was = before.get(key)
            if was is None:
                _add(lines, pin)
                continue
            values = {
                field: value
                for field in ("version", "digest")
                if (value := getattr(pin, field)) is not None
                and value != getattr(was, field)
            }
            if values:
                _set_fields(lines, pin, values)
    edited = "\n".join(lines) + "\n"
    try:
        written: Pins | None = parse_pins(edited)
    except ValueError:
        written = None
    if written != new:
        raise PinsError(
            f"couldn't edit {PINS_FILE.name} safely - keep every pin laid out "
            "the way its header describes"
        )
    return edited


# --- entry point --------------------------------------------------------------


def main(
    argv: Sequence[str] | None = None,
    *,
    pins_file: Path = PINS_FILE,
    package_sets: Path = PACKAGE_SETS_FILE,
) -> int:
    """
    Look every pin up and rewrite pins.toml with the results.

    Returns:
        int: The exit status - 1 when `--check` finds pins.toml out of date.
    """
    parser = argparse.ArgumentParser(
        prog=REFRESH_COMMAND,
        description=(
            "Move every pin in pins.toml to the newest version its track allows."
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="only report what would change; exit 1 if anything would",
    )
    args = parser.parse_args(argv)

    text = pins_file.read_text(encoding="utf-8")
    old = parse_pins(text, pins_file.name)
    new = latest_pins(in_step(old, load_catalog(package_sets).names()))
    changes = list(_changes(old, new))
    for change in changes:
        sys.stdout.write(f"{change}\n")
    if not changes:
        sys.stdout.write(f"{pins_file.name} is up to date.\n")
        return 0
    if args.check:
        sys.stdout.write(f"{pins_file.name} is out of date.\n")
        return 1
    pins_file.write_text(rewrite(text, old, new), encoding="utf-8")
    sys.stdout.write(f"Updated {pins_file.name} - review and commit the diff.\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
