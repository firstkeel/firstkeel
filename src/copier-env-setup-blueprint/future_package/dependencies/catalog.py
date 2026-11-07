# The packages a generated project depends on, and the versions it gets -
# the single source both pyproject.toml and package.json are rendered from.
# The lockfiles are not templates: copier.yml's _tasks generate them from
# those two files after rendering, so whatever ends up here is locked
# consistently.
#
# Two independent answers, joined only in dependencies():
#   package_set         WHICH packages - package_sets.toml, names only. The
#                       project type adds sets of its own on top (see
#                       future_package/project_types/).
#   version_constraint  HOW the manifests state them - a floor or an exact pin.
# The versions themselves always come from the [pypi] and [npm] pins in
# ../pins/pins.toml, a snapshot refreshed by hand with
# scripts/update_cached_versions - which also keeps those two tables in step
# with the packages named here.

import re
import tomllib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any

from future_package.pins.catalog import REFRESH_COMMAND, Datasource, Pin, pins, settled
from future_package.validation import parse_answer

PACKAGE_SETS_FILE = Path(__file__).parent / "package_sets.toml"


class Ecosystem(StrEnum):
    PYTHON = "python"
    NPM = "npm"


# The pins.toml table each ecosystem's versions are pinned in.
DATASOURCES: Mapping[Ecosystem, Datasource] = {
    Ecosystem.PYTHON: Datasource.PYPI,
    Ecosystem.NPM: Datasource.NPM,
}


class VersionConstraint(StrEnum):
    """The `version_constraint` answers."""

    MINIMUM = "minimum"
    FIXED = "fixed"


# The groups the manifest templates render, per ecosystem. pyproject.toml:
# "runtime" is [project.dependencies], "build" is [build-system] requires,
# the rest are [dependency-groups]. npm: "dev" is package.json's
# devDependencies, "agents" .devcontainer/agents/package.json's - the
# coding-agent CLIs, a manifest of their own so CI's `npm ci` never installs
# them.
GROUPS: Mapping[Ecosystem, tuple[str, ...]] = {
    Ecosystem.PYTHON: ("runtime", "build", "lint", "release", "dev"),
    Ecosystem.NPM: ("dev", "agents"),
}

# The ecosystems whose manifest approves install scripts per package -
# package.json's allowScripts. Nothing else gates them.
ALLOW_SCRIPTS_ECOSYSTEMS: frozenset[Ecosystem] = frozenset({Ecosystem.NPM})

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
    """package_sets.toml doesn't hold what it should."""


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
    # Whether the manifest approves its install scripts (npm's allowScripts).
    allow_scripts: bool = False


@dataclass(frozen=True)
class Catalog:
    # In file order, which is the questionnaire's order.
    sets: Mapping[str, PackageSet]
    notes: Mapping[Ecosystem, Mapping[str, str]]
    # The packages whose install scripts the manifest approves.
    allow_scripts: Mapping[Ecosystem, frozenset[str]]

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
        # What production needs is installed for development too: one entry,
        # the one production reads.
        python = merged[Ecosystem.PYTHON]
        for name in python["runtime"].keys() & python["dev"].keys():
            python["runtime"][name] = python["runtime"][name].merge(
                python["dev"].pop(name)
            )
        return {
            ecosystem: {
                group: sorted(by_name.values()) for group, by_name in groups.items()
            }
            for ecosystem, groups in merged.items()
        }

    def names(self) -> dict[Ecosystem, set[str]]:
        """
        Collect every package any set names - what pins.toml has to cover.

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


def _allow_scripts(
    raw: dict[str, Any], sets: Mapping[str, PackageSet]
) -> dict[Ecosystem, frozenset[str]]:
    named = Catalog(sets, {}, {}).names()
    allowed: dict[Ecosystem, frozenset[str]] = {
        ecosystem: frozenset() for ecosystem in Ecosystem
    }
    for key, value in raw.items():
        ecosystem = _ecosystem(key, "allow_scripts")
        if ecosystem not in ALLOW_SCRIPTS_ECOSYSTEMS:
            raise CatalogError(
                f"allow_scripts.{key}: {ecosystem} has no install scripts to allow"
            )
        names = _strings(value, f"allow_scripts.{key}")
        # A name no set uses is a typo, or a package that was dropped - either
        # way, an approval that silently covers nothing.
        unknown = sorted(set(names) - named[ecosystem])
        if unknown:
            raise CatalogError(
                f"allow_scripts.{key} names packages no set uses: {', '.join(unknown)}"
            )
        allowed[ecosystem] = frozenset(names)
    return allowed


def load_catalog(path: Path = PACKAGE_SETS_FILE) -> Catalog:
    """
    Read and validate package_sets.toml.

    Returns:
        Catalog: The sets and package notes it defines.

    Raises:
        CatalogError: If the file isn't shaped as its header describes.
    """
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = set(raw) - {"sets", "notes", "allow_scripts"}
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
    allow_scripts = _allow_scripts(
        _table(raw.get("allow_scripts", {}), "allow_scripts"), sets
    )
    return Catalog(sets, notes, allow_scripts)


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


def _pinned(
    wanted: Mapping[Ecosystem, Iterable[str]],
) -> dict[Ecosystem, dict[str, Pin]]:
    current = pins()
    pinned = {ecosystem: current[DATASOURCES[ecosystem]] for ecosystem in Ecosystem}
    missing = sorted(
        f"{ecosystem} {name}"
        for ecosystem, names in wanted.items()
        for name in names
        if name not in pinned[ecosystem]
    )
    if missing:
        raise CatalogError(f"no pin for {', '.join(missing)} - run {REFRESH_COMMAND}")
    return pinned


@cache
def dependencies(
    package_sets: tuple[str, ...], version_constraint: str
) -> dict[str, dict[str, tuple[Requirement, ...]]]:
    """
    Resolve the answers into what the manifests list.

    `package_sets` are merged: the `package_set` answer plus whatever the
    project type adds (future_package/project_types/catalog.py builds the
    tuple - a tuple, not a list, so the cache can key on it).

    Cached, so the templates can call it once per group while the versions
    are read only once per render.

    Returns:
        dict[str, dict[str, tuple[Requirement, ...]]]: Requirements by
            ecosystem, then group - every group present, empty when the set
            puts nothing there. Templates read e.g. `.python.lint`.
    """
    constraint = parse_answer(
        VersionConstraint, version_constraint, "version_constraint"
    )
    current = catalog()
    packages = current.packages(package_sets)
    wanted = {
        ecosystem: {package.name for group in groups.values() for package in group}
        for ecosystem, groups in packages.items()
    }
    pinned = _pinned(wanted)

    def requirement(ecosystem: Ecosystem, package: Package) -> Requirement:
        found = pinned[ecosystem][package.name]
        version, _ = settled(found)
        return Requirement(
            # The pin's package: the key it is pinned under may be another.
            str(Package(found.package, package.extras)),
            _SPECIFIERS[ecosystem, constraint].format(version),
            current.notes[ecosystem].get(package.name),
            package.name in current.allow_scripts[ecosystem],
        )

    return {
        str(ecosystem): {
            group: tuple(requirement(ecosystem, package) for package in group_packages)
            for group, group_packages in groups.items()
        }
        for ecosystem, groups in packages.items()
    }
