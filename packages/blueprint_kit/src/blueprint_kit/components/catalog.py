# Every component a generated project can have (model.py says what one is),
# validated here, and the one place the answers are turned into what they
# mean. Everything downstream works off the result:
#   copier.yml   offers component_choices(<category>) for each asked category
#                and computes `components` - every chosen one, in catalog
#                order - from resolve_components().
#   templates    read the chosen components' facts from
#                component_stack(components), and render their partials'
#                macros through contributions() (copier_extension.py).
#   manifests    get their package sets through project_dependencies()
#                (../project_types/catalog.py).
#
# Adding a component:
#   1. Add its spec to its category's module - nothing else registers it -
#      and, if it has text to add, its partial: templates/_partials/components/
#      <name>.jinja, with a macro per extension point (model.MACROS).
#   2. Add its package sets to ../dependencies/package_sets.toml and the
#      images it pulls to ../pins/pins.toml; then run
#      scripts/update_cached_versions.
#   3. Add its own files, gated on `'<name>' in components` in their paths -
#      with `example=True`, src/<package>/examples/<name>/ and
#      tests/examples/test_<name>_example.py inside the `use_examples` folders.
#   tests/unit/test_components.py fails on a spec or partial that breaks a
#   rule; tests/template/ renders every component.
#
# Adding a category: a member of Category and ASKED (model.py), a module here
# with its COMPONENTS, and a question of the same name in copier.yml whose
# answer resolve_components() is passed there. One that only means something
# next to another's components also goes in ASKED_WITH, its question gets the
# matching `when:`.

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache, cached_property
from pathlib import PurePosixPath

from blueprint_kit.components import (
    app,
    databases,
    dataframes,
    harnesses,
    notebooks,
    web_automation,
)
from blueprint_kit.components.model import (
    ASKED,
    ASKED_WITH,
    DEV_USER,
    Category,
    Component,
    Ignore,
    ImageCopy,
    Port,
    ServiceImage,
)

# Catalog order: the order every template lists the chosen components in,
# whatever order they were picked in.
CATALOG: tuple[Component, ...] = (
    *app.COMPONENTS,
    *harnesses.COMPONENTS,
    *databases.COMPONENTS,
    *web_automation.COMPONENTS,
    *notebooks.COMPONENTS,
    *dataframes.COMPONENTS,
)


# The anonymous volumes every project's workspace service has, before the
# components' own: the caches and environments its tools write into the repo.
WORKSPACE_CACHES: tuple[str, ...] = (
    "/workspace/.pytest_cache",
    "/workspace/.ruff_cache",
    "/workspace/.rumdl_cache",
    "/workspace/.mypy_cache",
    "/workspace/.venv",
    "/workspace/.hypothesis",
    "/workspace/node_modules",
)


class ComponentError(ValueError):
    """A component, or a choice of them, breaks a rule - the message names it."""


# --- the catalog's own rules --------------------------------------------------


def _check_references(component: Component, known: Mapping[str, Component]) -> None:
    where = f"component {component.name!r}"
    categories = {str(category) for category in Category}
    for field_name, names in (
        ("requires", component.requires),
        ("conflicts", component.conflicts),
        ("selected_with", component.selected_with),
    ):
        for name in names:
            if name == component.name:
                raise ComponentError(f"{where}: {field_name} names itself")
            in_category = field_name == "selected_with" and name in categories
            if name not in known and not in_category:
                raise ComponentError(f"{where}: {field_name} names unknown {name!r}")
    for name in component.requires:
        if known[name].selected_with:
            raise ComponentError(
                f"{where}: requires {name!r}, which is only ever selected with "
                "others - require those instead"
            )


def _check_named_volumes(component: Component) -> None:
    # Under the dev user's home, so the Dockerfile can create each mount point
    # owned by that user.
    for volume, path in component.named_volumes.items():
        relative = PurePosixPath(path)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ComponentError(
                f"component {component.name!r}: named volume {volume!r} mounts at "
                f"{path!r} - give the path relative to {DEV_USER.home}, like '.tool'"
            )


def check_catalog(catalog: Iterable[Component]) -> dict[str, Component]:
    """
    Validate a catalog - the rules that hold whatever is chosen.

    Returns:
        dict[str, Component]: The components by name, in catalog order.

    Raises:
        ComponentError: If one of them breaks a rule - the message names it.
    """
    known: dict[str, Component] = {}
    for component in catalog:
        if component.name in known:
            raise ComponentError(f"two components are named {component.name!r}")
        if component.name in {str(category) for category in Category}:
            raise ComponentError(
                f"component {component.name!r} is named after a category - "
                "selected_with couldn't tell the two apart"
            )
        known[component.name] = component
    for component in known.values():
        where = f"component {component.name!r}"
        _check_references(component, known)
        _check_named_volumes(component)
        if component.category is not Category.APP:
            # The project type decides what the project is: one production
            # image, one console script.
            if component.service_image is not None:
                raise ComponentError(
                    f"{where}: only an app component can own the production image"
                )
            if component.console_script is not None:
                raise ComponentError(
                    f"{where}: only an app component can own the console script"
                )
        if component.category is Category.APP and component.selected_with:
            raise ComponentError(f"{where}: app components are picked by project types")
    return known


@cache
def components() -> dict[str, Component]:
    """Validate CATALOG - once per process."""
    return check_catalog(CATALOG)


def component(name: str) -> Component:
    """
    Look up a component, for the templates and its partial.

    Returns:
        Component: Its spec.

    Raises:
        ComponentError: If there is no such component.
    """
    try:
        return components()[name]
    except KeyError:
        raise ComponentError(f"unknown component {name!r}") from None


def component_choices(category: str) -> dict[str, str]:
    """
    List a question's choices, for copier.yml's `choices:`.

    Returns:
        dict[str, str]: Each offered component's label mapped to its name, in
            catalog order - never the ones only selected with others.

    Raises:
        ComponentError: If the category isn't one copier.yml asks about.
    """
    if category not in ASKED:
        raise ComponentError(f"{category!r} is no question - expected one of {ASKED}")
    return {
        spec.label: spec.name
        for spec in components().values()
        if spec.category == category and not spec.selected_with
    }


# --- what a choice of them means ----------------------------------------------


def _holds(trigger: str, selected: set[str]) -> bool:
    if trigger in {str(category) for category in Category}:
        return any(components()[name].category == trigger for name in selected)
    return trigger in selected


def _close(chosen: set[str]) -> set[str]:
    # Add what the chosen ones require and what they select together, until
    # nothing more comes along.
    selected = set(chosen)
    while True:
        added = {
            required for name in selected for required in components()[name].requires
        }
        added |= {
            spec.name
            for spec in components().values()
            if spec.selected_with
            and all(_holds(trigger, selected) for trigger in spec.selected_with)
        }
        if added <= selected:
            return selected
        selected |= added


def _one_owner(selected: list[Component], what: str, owns: str) -> None:
    owners = [spec.name for spec in selected if getattr(spec, owns) is not None]
    if len(owners) > 1:
        raise ComponentError(
            f"{' and '.join(owners)} each bring {what} - a project has one. Pick "
            "a project type with only one of them."
        )


def _unique(what: str, claims: dict[str, list[str]]) -> None:
    # `claims` maps each claimed value to the components claiming it.
    for value, names in claims.items():
        if len(names) > 1:
            raise ComponentError(
                f"{' and '.join(names)} both claim {what} {value} - change one of "
                "their specs"
            )


def check_selection(selected: list[Component]) -> None:
    """
    Validate a choice of components - the rules that depend on the choice.

    Raises:
        ComponentError: If two of them conflict, claim what only one can have,
            or lack the category they are asked with - the message names them
            and the fix.
    """
    names = {spec.name for spec in selected}
    categories = {spec.category for spec in selected}
    for spec in selected:
        needed = ASKED_WITH.get(spec.category, frozenset())
        if needed and not needed & categories:
            raise ComponentError(
                f"{spec.name} needs one of {' or '.join(sorted(needed))} to be "
                f"used with - choose one, or leave {spec.category} empty"
            )
        for other in spec.conflicts:
            if other in names:
                raise ComponentError(
                    f"{spec.name} and {other} can't be combined - choose one of them"
                )
    _one_owner(selected, "the production image", "service_image")
    _one_owner(selected, "the console script", "console_script")
    ports: dict[str, list[str]] = {}
    volumes: dict[str, list[str]] = {}
    for spec in selected:
        for port in spec.ports:
            ports.setdefault(str(port.number), []).append(spec.name)
        for volume in spec.named_volumes:
            volumes.setdefault(volume, []).append(spec.name)
        if spec.service is not None:
            volumes.setdefault(f"{spec.name}-data", []).append(spec.name)
    _unique("port", ports)
    _unique("volume", volumes)


def resolve_components(**answers: Iterable[str]) -> tuple[str, ...]:
    """
    Turn the answers into every component the project gets.

    Each keyword is a category - an asked one's question, or `app` for the
    project type's - and its value the components chosen there.

    Returns:
        tuple[str, ...]: The chosen components, what they require and what
            they select together - in catalog order.

    Raises:
        ComponentError: If an answer names no component of its category, or
            the components break a rule together.
    """
    chosen: set[str] = set()
    for category, names in answers.items():
        if category not in {str(c) for c in Category}:
            raise ComponentError(f"unknown category {category!r}")
        for name in names:
            spec = components().get(name)
            if spec is None or spec.category != category or spec.selected_with:
                raise ComponentError(f"unknown {category} answer {name!r}")
            chosen.add(name)
    selected = _close(chosen)
    ordered = [spec for spec in components().values() if spec.name in selected]
    check_selection(ordered)
    return tuple(spec.name for spec in ordered)


def _first_seen[T](values: Iterable[T]) -> tuple[T, ...]:
    return tuple(dict.fromkeys(values))


@dataclass(frozen=True)
class Stack:
    """What the chosen components add up to - the facts the templates loop over."""

    components: tuple[Component, ...]

    @cached_property
    def names(self) -> tuple[str, ...]:
        return tuple(spec.name for spec in self.components)

    def in_category(self, category: str) -> tuple[str, ...]:
        """
        Pick the chosen components of one category.

        Returns:
            tuple[str, ...]: Their names, in catalog order.
        """
        return tuple(spec.name for spec in self.components if spec.category == category)

    @cached_property
    def services(self) -> tuple[Component, ...]:
        """The components that run a service of their own."""
        return tuple(spec for spec in self.components if spec.service is not None)

    @cached_property
    def service_image(self) -> ServiceImage | None:
        """What the production image runs - None when there is no such image."""
        return next(
            (spec.service_image for spec in self.components if spec.service_image),
            None,
        )

    @cached_property
    def console_script(self) -> str | None:
        return next(
            (spec.console_script for spec in self.components if spec.console_script),
            None,
        )

    @cached_property
    def image_copies(self) -> tuple[ImageCopy, ...]:
        return _first_seen(
            copy for spec in self.components for copy in spec.image_copies
        )

    @cached_property
    def images(self) -> tuple[str, ...]:
        """The images the copies come out of - a Dockerfile stage each."""
        return _first_seen(copy.image for copy in self.image_copies)

    @cached_property
    def apt_packages(self) -> tuple[str, ...]:
        """Sorted, as hadolint and a reader expect an apt-get list."""
        return tuple(
            sorted(
                {package for spec in self.components for package in spec.apt_packages}
            )
        )

    @cached_property
    def named_volumes(self) -> dict[str, str]:
        """Each named volume's mount point, in DEV_USER's home."""
        return {
            volume: f"{DEV_USER.home}/{path}"
            for spec in self.components
            for volume, path in spec.named_volumes.items()
        }

    @cached_property
    def anonymous_volumes(self) -> tuple[str, ...]:
        """WORKSPACE_CACHES, then the components' own."""
        return _first_seen(
            (
                *WORKSPACE_CACHES,
                *(path for spec in self.components for path in spec.anonymous_volumes),
            )
        )

    @cached_property
    def volumes(self) -> tuple[str, ...]:
        """Every named volume compose declares - the services' data volumes too."""
        return (
            *self.named_volumes,
            *(f"{spec.name}-data" for spec in self.services),
        )

    @cached_property
    def vscode_extensions(self) -> tuple[str, ...]:
        return _first_seen(
            extension
            for spec in self.components
            for extension in spec.vscode_extensions
        )

    @cached_property
    def ports(self) -> tuple[Port, ...]:
        return tuple(port for spec in self.components for port in spec.ports)

    @cached_property
    def gitignore(self) -> tuple[Ignore, ...]:
        return _first_seen(
            entry for spec in self.components for entry in spec.gitignore
        )

    @cached_property
    def examples(self) -> tuple[str, ...]:
        """The chosen components with a starter example."""
        return tuple(spec.name for spec in self.components if spec.example)

    @cached_property
    def questions(self) -> tuple[str, ...]:
        """The copier.yml questions only the chosen components are asked."""
        return _first_seen(
            question for spec in self.components for question in spec.questions
        )

    @cached_property
    def package_sets(self) -> tuple[str, ...]:
        return tuple(
            package_set for spec in self.components for package_set in spec.package_sets
        )

    @cached_property
    def required_by(self) -> dict[str, tuple[str, ...]]:
        """Each chosen component another one requires, with those that do."""
        needed: dict[str, list[str]] = {}
        for spec in self.components:
            for required in spec.requires:
                needed.setdefault(required, []).append(spec.name)
        return {name: tuple(by) for name, by in needed.items()}


@cache
def _stack(names: tuple[str, ...]) -> Stack:
    selected = [component(name) for name in names]
    check_selection(selected)
    return Stack(tuple(selected))


def component_stack(names: Iterable[str]) -> Stack:
    """
    Add up the chosen components, for the templates.

    Returns:
        Stack: Their facts - cached, so every template shares one.

    Raises:
        ComponentError: If one of them is no such component, or they break a
            rule together.
    """
    return _stack(tuple(names))
