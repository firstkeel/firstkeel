# The kinds of project the template generates - project_types.toml, read and
# validated here, and the one place a type's name is turned into what it
# means. Everything downstream works off the result:
#   copier.yml   offers project_type_choices(), computes `features` from
#                project_type_spec() and passes its components to
#                resolve_components() (../components/catalog.py).
#   templates    switch on `features` and the components, never on a type's
#                name.
#   manifests    get project_dependencies(): the type's package sets merged
#                with the `package_set` answer and every chosen component's.

import tomllib
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any

from future_package.components.catalog import component_stack, components
from future_package.components.model import Category
from future_package.dependencies import catalog as dependency_catalog
from future_package.dependencies.catalog import Requirement

PROJECT_TYPES_FILE = Path(__file__).parent / "project_types.toml"


class Feature(StrEnum):
    """What a generated project can have - the names templates test for."""

    DISTRIBUTABLE = "distributable"


class ProjectTypeError(ValueError):
    """project_types.toml doesn't hold what it should."""


@dataclass(frozen=True)
class ProjectType:
    name: str
    label: str
    description: str
    # In file order, duplicates rejected - stable for `features` in copier.yml.
    features: tuple[Feature, ...]
    # Its app components, in file order.
    components: tuple[str, ...]
    # Merged into the `package_set` answer's packages.
    package_sets: tuple[str, ...]


# --- loading ------------------------------------------------------------------

_KEYS = {"label", "description", "features", "components", "package_sets"}


def _text(raw: Mapping[str, Any], key: str, where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value:
        raise ProjectTypeError(f"{where}.{key} must be a non-empty string")
    return value


def _names(raw: Mapping[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ProjectTypeError(f"{where}.{key} must be a list of strings")
    if len(set(value)) != len(value):
        raise ProjectTypeError(f"{where}.{key} lists a name twice")
    return tuple(value)


def _parse_type(
    name: str,
    raw: object,
    known_sets: Collection[str],
    known_components: Mapping[str, Category],
) -> ProjectType:
    where = f"types.{name}"
    if not isinstance(raw, dict):
        raise ProjectTypeError(f"{where} must be a table")
    unknown = set(raw) - _KEYS
    if unknown:
        raise ProjectTypeError(f"{where}: unknown keys {sorted(unknown)}")
    features = []
    for feature in _names(raw, "features", where):
        try:
            features.append(Feature(feature))
        except ValueError:
            raise ProjectTypeError(
                f"{where}: unknown feature {feature!r} "
                f"(expected one of {', '.join(Feature)})"
            ) from None
    app_components = _names(raw, "components", where)
    for component in app_components:
        if known_components.get(component) is not Category.APP:
            raise ProjectTypeError(
                f"{where}: {component!r} is no app component (components/app.py)"
            )
    package_sets = _names(raw, "package_sets", where)
    for package_set in package_sets:
        if package_set not in known_sets:
            raise ProjectTypeError(
                f"{where}: unknown package set {package_set!r} "
                "(not in package_sets.toml)"
            )
    return ProjectType(
        name=name,
        label=_text(raw, "label", where),
        description=_text(raw, "description", where),
        features=tuple(features),
        components=app_components,
        package_sets=package_sets,
    )


def load_project_types(
    known_sets: Collection[str],
    known_components: Mapping[str, Category],
    path: Path = PROJECT_TYPES_FILE,
) -> dict[str, ProjectType]:
    """
    Read and validate project_types.toml.

    `known_sets` are the package sets a type may pull in - those of
    package_sets.toml, outside of tests - and `known_components` the
    components' categories, by name.

    Returns:
        dict[str, ProjectType]: The types by name, in file order.

    Raises:
        ProjectTypeError: If the file isn't shaped as its header describes.
    """
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = set(raw) - {"types"}
    if unknown:
        raise ProjectTypeError(f"{path.name}: unknown top-level keys {sorted(unknown)}")
    types = raw.get("types", {})
    if not isinstance(types, dict) or not types:
        raise ProjectTypeError(f"{path.name} must define at least one [types.<name>]")
    return {
        name: _parse_type(name, body, known_sets, known_components)
        for name, body in types.items()
    }


@cache
def project_types() -> dict[str, ProjectType]:
    """Read project_types.toml - once per process."""
    return load_project_types(
        dependency_catalog.catalog().sets,
        {name: spec.category for name, spec in components().items()},
    )


# --- what the templates call --------------------------------------------------


def project_type_choices() -> dict[str, str]:
    """
    List the `project_type` choices, for copier.yml's `choices:`.

    Returns:
        dict[str, str]: Each type's label mapped to its name.
    """
    return {spec.label: name for name, spec in project_types().items()}


def project_type_spec(name: str) -> ProjectType:
    """
    Look up what a `project_type` answer means.

    Returns:
        ProjectType: The type's definition.

    Raises:
        ValueError: If there is no such type.
    """
    try:
        return project_types()[name]
    except KeyError:
        raise ValueError(f"unknown project_type {name!r}") from None


def project_dependencies(
    project_type: str,
    package_set: str,
    version_constraint: str,
    chosen_components: Iterable[str] = (),
) -> dict[str, dict[str, tuple[Requirement, ...]]]:
    """
    Resolve the answers into what the manifests list - see dependencies().

    Returns:
        dict[str, dict[str, tuple[Requirement, ...]]]: Requirements by
            ecosystem, then group: the `package_set` answer's packages plus
            the project type's own and every chosen component's.
    """
    return dependency_catalog.dependencies(
        (
            *project_type_spec(project_type).package_sets,
            package_set,
            *component_stack(chosen_components).package_sets,
        ),
        version_constraint,
    )
