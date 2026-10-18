# The packages a generated project depends on, and the versions it gets -
# the single source both pyproject.toml and package.json are rendered from.
# The lockfiles are not templates: copier.yml's _tasks generate them from
# those two files after rendering, so whatever ends up here is locked
# consistently.
#
# Three independent answers, joined only in dependencies():
#   package_set         WHICH packages - package_sets.toml, names only. The
#                       project type adds sets of its own on top (see
#                       future_package/project_types/).
#   version_source      WHERE their versions come from - cached_versions.json
#                       (a snapshot refreshed by hand with
#                       scripts/update_cached_versions) or the registries, live.
#   version_constraint  HOW the manifests state them - a floor or an exact pin.

import json
import re
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any

from future_package.dependencies.registry import (
    get_latest_npm_version,
    get_latest_pypi_version,
)

_HERE = Path(__file__).parent
PACKAGE_SETS_FILE = _HERE / "package_sets.toml"
CACHED_VERSIONS_FILE = _HERE / "cached_versions.json"
REFRESH_COMMAND = "scripts/update_cached_versions"
# Registry lookups are network-bound, so they run side by side - one round
# trip of latency instead of one per package.
MAX_LOOKUP_WORKERS = 8


class Ecosystem(StrEnum):
    PYTHON = "python"
    NPM = "npm"


class VersionSource(StrEnum):
    """The `version_source` answers."""

    CACHED = "cached"
    LATEST = "latest"


class VersionConstraint(StrEnum):
    """The `version_constraint` answers."""

    MINIMUM = "minimum"
    FIXED = "fixed"


# The groups the manifest templates render, per ecosystem. pyproject.toml:
# "runtime" is [project.dependencies], the rest are [dependency-groups].
# package.json: "dev" is devDependencies.
GROUPS: Mapping[Ecosystem, tuple[str, ...]] = {
    Ecosystem.PYTHON: ("runtime", "lint", "release", "dev"),
    Ecosystem.NPM: ("dev",),
}

# How each manifest spells a version for each constraint. The caret is npm's
# default range: same major, at least this version.
_SPECIFIERS: Mapping[tuple[Ecosystem, VersionConstraint], str] = {
    (Ecosystem.PYTHON, VersionConstraint.MINIMUM): ">={}",
    (Ecosystem.PYTHON, VersionConstraint.FIXED): "=={}",
    (Ecosystem.NPM, VersionConstraint.MINIMUM): "^{}",
    (Ecosystem.NPM, VersionConstraint.FIXED): "{}",
}

# A bare package name - npm's may be scoped - with optional extras. No
# version: that is exactly what package_sets.toml must not contain.
_PACKAGE = re.compile(
    r"(?P<name>(?:@[a-z0-9][a-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]*)"
    r"(?:\[(?P<extras>[A-Za-z0-9][A-Za-z0-9._-]*(?:,[A-Za-z0-9][A-Za-z0-9._-]*)*)\])?"
)


class CatalogError(ValueError):
    """package_sets.toml or cached_versions.json doesn't hold what it should."""


@dataclass(frozen=True, order=True)
class Package:
    # The bare name: the key versions and notes are stored under.
    name: str
    # Sorted, so the same extras always spell the same requirement.
    extras: tuple[str, ...] = ()

    @classmethod
    def parse(cls, spec: str) -> Package:
        """
        Read a package as package_sets.toml spells it: `name` or `name[a,b]`.

        Returns:
            Package: The parsed package.

        Raises:
            CatalogError: If it isn't a bare name with optional extras.
        """
        match = _PACKAGE.fullmatch(spec)
        if match is None:
            raise CatalogError(
                f"malformed package {spec!r}: expected a bare name, optionally "
                "with [extras] - versions don't belong in package_sets.toml"
            )
        extras = match["extras"]
        return cls(
            match["name"], tuple(sorted(set(extras.split(",")))) if extras else ()
        )

    def merge(self, other: Package) -> Package:
        """
        Combine two mentions of the same package.

        Returns:
            Package: The package with the extras of both.
        """
        return Package(self.name, tuple(sorted({*self.extras, *other.extras})))

    def __str__(self) -> str:
        """Spell the package as a manifest does: `name` or `name[a,b]`."""
        return f"{self.name}[{','.join(self.extras)}]" if self.extras else self.name


@dataclass(frozen=True)
class PackageSet:
    name: str
    # None for a building block: project types and other sets use it, the
    # questionnaire doesn't offer it.
    label: str | None
    extends: tuple[str, ...]
    # Only what this set adds itself - Catalog.packages() folds in the sets it
    # extends.
    packages: Mapping[Ecosystem, Mapping[str, tuple[Package, ...]]]


@dataclass(frozen=True)
class Requirement:
    """A package as the manifest spells it: `name` then `version`."""

    # With extras for Python, e.g. `pydantic[email]`.
    name: str
    # The full specifier: `>=2.13.4` / `==2.13.4` (Python), `^3.9.6` / `3.9.6` (npm).
    version: str
    comment: str | None = None


Versions = dict[Ecosystem, dict[str, str]]


@dataclass(frozen=True)
class Catalog:
    # In file order, which is the questionnaire's order.
    sets: Mapping[str, PackageSet]
    notes: Mapping[Ecosystem, Mapping[str, str]]

    def choices(self) -> dict[str, str]:
        """
        List the `package_set` choices - the sets with a label.

        Returns:
            dict[str, str]: Each set's label mapped to its name, as copier's
                `choices:` expects them.
        """
        return {
            package_set.label: name
            for name, package_set in self.sets.items()
            if package_set.label is not None
        }

    def packages(
        self, set_names: Iterable[str]
    ) -> dict[Ecosystem, dict[str, list[Package]]]:
        """
        List everything some sets put into the manifests, extended sets included.

        Returns:
            dict[Ecosystem, dict[str, list[Package]]]: Every group of every
                ecosystem - empty when the set adds nothing there - each
                sorted by name, the order npm and uv write themselves.

        Raises:
            ValueError: If one of them is no such set.
        """
        set_names = list(set_names)
        for set_name in set_names:
            if set_name not in self.sets:
                raise ValueError(f"unknown package_set {set_name!r}")
        merged: dict[Ecosystem, dict[str, dict[str, Package]]] = {
            ecosystem: {group: {} for group in GROUPS[ecosystem]}
            for ecosystem in Ecosystem
        }
        # One `seen` for all of them, so a set two of them share counts once.
        seen: set[str] = set()
        lineage = (
            package_set
            for set_name in set_names
            for package_set in self._lineage(set_name, seen)
        )
        for package_set in lineage:
            for ecosystem, groups in package_set.packages.items():
                for group, packages in groups.items():
                    by_name = merged[ecosystem][group]
                    for package in packages:
                        known = by_name.get(package.name)
                        by_name[package.name] = (
                            package if known is None else known.merge(package)
                        )
        return {
            ecosystem: {
                group: sorted(by_name.values()) for group, by_name in groups.items()
            }
            for ecosystem, groups in merged.items()
        }

    def names(self) -> dict[Ecosystem, set[str]]:
        """
        Collect every package any set names - what the cache has to cover.

        Returns:
            dict[Ecosystem, set[str]]: The bare names, per ecosystem.
        """
        names: dict[Ecosystem, set[str]] = {ecosystem: set() for ecosystem in Ecosystem}
        for package_set in self.sets.values():
            for ecosystem, groups in package_set.packages.items():
                for packages in groups.values():
                    names[ecosystem].update(package.name for package in packages)
        return names

    def _lineage(self, set_name: str, seen: set[str]) -> Iterator[PackageSet]:
        # Depth-first, extended sets before the set itself, each set once -
        # also when two of its ancestors share one (a diamond).
        if set_name in seen:
            return
        seen.add(set_name)
        package_set = self.sets[set_name]
        for parent in package_set.extends:
            yield from self._lineage(parent, seen)
        yield package_set


# --- loading ------------------------------------------------------------------


def _table(value: object, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CatalogError(f"{where} must be a table")
    return value


def _strings(value: object, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise CatalogError(f"{where} must be a list of strings")
    return value


def _ecosystem(key: str, where: str) -> Ecosystem:
    try:
        return Ecosystem(key)
    except ValueError:
        raise CatalogError(f"{where}: unknown ecosystem {key!r}") from None


def _parse_set(name: str, raw: dict[str, Any]) -> PackageSet:
    where = f"sets.{name}"
    raw = dict(raw)
    label = raw.pop("label", None)
    if label is not None and (not isinstance(label, str) or not label):
        raise CatalogError(f"{where}.label must be a non-empty string")
    extends = tuple(_strings(raw.pop("extends", []), f"{where}.extends"))
    packages: dict[Ecosystem, dict[str, tuple[Package, ...]]] = {}
    for key, groups in raw.items():
        ecosystem = _ecosystem(key, where)
        packages[ecosystem] = {}
        for group, specs in _table(groups, f"{where}.{key}").items():
            if group not in GROUPS[ecosystem]:
                raise CatalogError(
                    f"{where}.{key}: unknown group {group!r} "
                    f"(expected one of {', '.join(GROUPS[ecosystem])})"
                )
            parsed = [
                Package.parse(spec)
                for spec in _strings(specs, f"{where}.{key}.{group}")
            ]
            if ecosystem is Ecosystem.NPM and any(p.extras for p in parsed):
                raise CatalogError(
                    f"{where}.{key}.{group}: npm packages have no extras"
                )
            packages[ecosystem][group] = tuple(parsed)
    return PackageSet(name, label, extends, packages)


def _check_extends(sets: Mapping[str, PackageSet]) -> None:
    # Unknown parents and cycles fail at load time, so packages() never has
    # to guard against them.
    visiting: list[str] = []
    done: set[str] = set()

    def visit(name: str) -> None:
        if name in done:
            return
        if name in visiting:
            cycle = " -> ".join([*visiting[visiting.index(name) :], name])
            raise CatalogError(f"sets extend each other in a cycle: {cycle}")
        visiting.append(name)
        for parent in sets[name].extends:
            if parent not in sets:
                raise CatalogError(f"sets.{name} extends unknown set {parent!r}")
            visit(parent)
        visiting.pop()
        done.add(name)

    for name in sets:
        visit(name)


def load_catalog(path: Path = PACKAGE_SETS_FILE) -> Catalog:
    """
    Read and validate package_sets.toml.

    Returns:
        Catalog: The sets and package notes it defines.

    Raises:
        CatalogError: If the file isn't shaped as its header describes.
    """
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = set(raw) - {"sets", "notes"}
    if unknown:
        raise CatalogError(f"{path.name}: unknown top-level keys {sorted(unknown)}")
    sets = {
        name: _parse_set(name, _table(body, f"sets.{name}"))
        for name, body in _table(raw.get("sets", {}), "sets").items()
    }
    if not any(package_set.label is not None for package_set in sets.values()):
        raise CatalogError(f"{path.name} offers no set to choose (none has a label)")
    _check_extends(sets)
    notes: dict[Ecosystem, dict[str, str]] = {ecosystem: {} for ecosystem in Ecosystem}
    for key, table in _table(raw.get("notes", {}), "notes").items():
        ecosystem = _ecosystem(key, "notes")
        for name, note in _table(table, f"notes.{key}").items():
            if not isinstance(note, str):
                raise CatalogError(f"notes.{key}.{name} must be a string")
            notes[ecosystem][name] = note
    return Catalog(sets, notes)


def load_cached_versions(path: Path = CACHED_VERSIONS_FILE) -> Versions:
    """
    Read cached_versions.json.

    Returns:
        Versions: Each ecosystem's package names mapped to their versions.

    Raises:
        CatalogError: If the file isn't `{ecosystem: {name: version}}`.
    """
    raw = _table(json.loads(path.read_text(encoding="utf-8")), path.name)
    versions: Versions = {ecosystem: {} for ecosystem in Ecosystem}
    for key, table in raw.items():
        ecosystem = _ecosystem(key, path.name)
        for name, version in _table(table, f"{path.name}: {key}").items():
            if not isinstance(version, str):
                raise CatalogError(f"{path.name}: {key}.{name} must be a string")
            versions[ecosystem][name] = version
    return versions


def dump_cached_versions(versions: Versions, path: Path = CACHED_VERSIONS_FILE) -> None:
    # Sorted keys and a trailing newline: a refresh's diff shows only the
    # versions that moved, and prettier is happy with the file as written.
    data = {
        str(ecosystem): dict(sorted(names.items()))
        for ecosystem, names in versions.items()
    }
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


@cache
def catalog() -> Catalog:
    """Read package_sets.toml - once per process."""
    return load_catalog()


def package_set_choices() -> dict[str, str]:
    """
    List the `package_set` choices, for copier.yml's `choices:`.

    Returns:
        dict[str, str]: Each set's label mapped to its name.
    """
    return catalog().choices()


# --- versions -----------------------------------------------------------------


def _latest_lookup(ecosystem: Ecosystem) -> Callable[[str], str]:
    # Resolved at call time rather than in a module-level dict, so tests can
    # swap the module attributes out.
    if ecosystem is Ecosystem.PYTHON:
        return get_latest_pypi_version
    return get_latest_npm_version


def latest_versions(wanted: Mapping[Ecosystem, Iterable[str]]) -> Versions:
    """
    Look the newest release of every wanted package up on its registry.

    All lookups run concurrently; the first failure aborts the lot.

    Returns:
        Versions: Each wanted name mapped to its newest version.
    """
    jobs = sorted(
        {(ecosystem, name) for ecosystem, names in wanted.items() for name in names}
    )
    versions: Versions = {ecosystem: {} for ecosystem in Ecosystem}
    if not jobs:
        return versions
    with ThreadPoolExecutor(max_workers=min(MAX_LOOKUP_WORKERS, len(jobs))) as pool:
        found = pool.map(lambda job: _latest_lookup(job[0])(job[1]), jobs)
        for (ecosystem, name), version in zip(jobs, found, strict=True):
            versions[ecosystem][name] = version
    return versions


def _cached_versions(wanted: Mapping[Ecosystem, Iterable[str]]) -> Versions:
    cached = load_cached_versions()
    missing = sorted(
        f"{ecosystem} {name}"
        for ecosystem, names in wanted.items()
        for name in names
        if name not in cached[ecosystem]
    )
    if missing:
        raise CatalogError(
            f"no cached version for {', '.join(missing)} - run {REFRESH_COMMAND}"
        )
    return cached


def _answer[E: StrEnum](kind: type[E], value: str, question: str) -> E:
    try:
        return kind(value)
    except ValueError:
        raise ValueError(f"unknown {question} {value!r}") from None


@cache
def dependencies(
    package_sets: tuple[str, ...], version_source: str, version_constraint: str
) -> dict[str, dict[str, tuple[Requirement, ...]]]:
    """
    Resolve the answers into what the manifests list.

    `package_sets` are merged: the `package_set` answer plus whatever the
    project type adds (future_package/project_types/catalog.py builds the
    tuple - a tuple, not a list, so the cache can key on it).

    Cached, so the templates can call it once per group while the versions
    are read - or looked up over the network - only once per render.

    Returns:
        dict[str, dict[str, tuple[Requirement, ...]]]: Requirements by
            ecosystem, then group - every group present, empty when the set
            puts nothing there. Templates read e.g. `.python.lint`.
    """
    source = _answer(VersionSource, version_source, "version_source")
    constraint = _answer(VersionConstraint, version_constraint, "version_constraint")
    current = catalog()
    packages = current.packages(package_sets)
    wanted = {
        ecosystem: {package.name for group in groups.values() for package in group}
        for ecosystem, groups in packages.items()
    }
    versions = (
        latest_versions(wanted)
        if source is VersionSource.LATEST
        else _cached_versions(wanted)
    )
    return {
        str(ecosystem): {
            group: tuple(
                Requirement(
                    str(package),
                    _SPECIFIERS[ecosystem, constraint].format(
                        versions[ecosystem][package.name]
                    ),
                    current.notes[ecosystem].get(package.name),
                )
                for package in group_packages
            )
            for group, group_packages in groups.items()
        }
        for ecosystem, groups in packages.items()
    }
