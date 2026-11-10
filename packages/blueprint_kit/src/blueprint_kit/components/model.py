# The model every optional part of a generated project is written in - a
# component: a database, a web tool, a coding harness, the web API. A
# component is two things, both keyed by its name:
#   its spec      a Component below - the facts: packages, images, ports,
#                 volumes... One per component, in the category modules next
#                 to this one (databases.py, web_automation.py, ...).
#   its partial   templates/_partials/components/<name>.jinja (optional) - the text:
#                 Jinja macros named after the extension point they fill, from
#                 MACROS below. A partial defines only the ones it has
#                 something for.
# The shared templates never name a component: they loop over what the
# chosen components declare (catalog.Stack) and render each one's macros
# (`contributions()` in copier_extension.py). A component's own files - its
# module, tests and example - are gated on it by name instead, as Copier
# gates files: `{% if '<name>' in components %}` in their path.
#
# What is derived, never declared: the workspace's depends_on (every
# service), CI's service containers and the job that reads their images
# (every service), Dependabot's docker-compose entry and the hold on each
# service's major, the compose `volumes:` list (named volumes plus each
# service's data volume), and the include_examples question (any `example`).

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final


@dataclass(frozen=True)
class DevUser:
    """
    The devcontainer's user - never root.

    The Dockerfile's dev stage creates it and ends on its UID, devcontainer.json
    makes it VS Code's remoteUser, and its home holds every named volume.
    Only the UID crosses the bind mount: 1000 is the first user's on WSL and
    most Linux distros, and VS Code renumbers it to the host user's when that
    is another one (updateRemoteUserUID).
    """

    name: str
    uid: int

    @property
    def home(self) -> str:
        return f"/home/{self.name}"


DEV_USER: Final = DevUser("dev", 1000)


class Category(StrEnum):
    """
    Where a component is offered.

    Each asked category is a copier.yml question of the same name, a
    multiselect over its components. APP is never asked: project types
    (project_types.toml) pick from it.
    """

    APP = "app"
    HARNESSES = "harnesses"
    DATABASES = "databases"
    WEB_AUTOMATION = "web_automation"
    NOTEBOOKS = "notebooks"
    DATAFRAMES = "dataframes"


# The categories copier.yml asks about, in the questionnaire's order.
ASKED: tuple[Category, ...] = (
    Category.HARNESSES,
    Category.DATABASES,
    Category.WEB_AUTOMATION,
    Category.NOTEBOOKS,
    Category.DATAFRAMES,
)

# The asked categories that only mean something next to another's components:
# the question's `when:` in copier.yml skips it without one of these, and an
# answer given anyway (`--data`) fails the render instead of being dropped.
ASKED_WITH: Mapping[Category, frozenset[Category]] = {
    Category.DATAFRAMES: frozenset({Category.DATABASES, Category.NOTEBOOKS}),
}


@dataclass(frozen=True)
class Service:
    """
    A container of its own, named after its component.

    It runs in .devcontainer/docker-compose.yml on the project network only -
    no published ports - and as a service container in CI's test job. Its
    image is the [docker.<component>] pin in pins.toml; its data lives in
    the named volume `<acronym>-<component>-data`.
    """

    # The port its clients connect on - on the project network, and as CI's
    # service container publishes it.
    port: int
    # Where the image keeps its data: the data volume mounts here.
    data_path: str
    # A shell command that succeeds once it accepts connections - its compose
    # healthcheck (CMD-SHELL) and CI's --health-cmd. Both quote it in double
    # quotes, so it holds neither those nor backslashes; compose's `$$` comes
    # from the template.
    healthcheck: str


@dataclass(frozen=True)
class ServiceImage:
    """
    What the production image runs - the Dockerfile's `service` stage.

    One component at most owns it, and only an APP one: a project builds
    one production image, and the project type decides what it is.
    """

    # The command, exec form; `{package}` stands for the package name.
    command: tuple[str, ...]
    # ENTRYPOINT when the command takes arguments (`docker run <image> <url>`),
    # CMD otherwise - so `docker run <image> python -c ...` still overrides it.
    takes_arguments: bool = False
    # The port it serves on: EXPOSEd, and published in the README's example.
    port: int | None = None
    # What the README's `docker run` example passes it.
    example_arguments: tuple[str, ...] = ()

    def argv(self, package_name: str) -> list[str]:
        """
        Spell the command out for a package.

        Returns:
            list[str]: The command, with the package name in place.
        """
        return [part.format(package=package_name) for part in self.command]


@dataclass(frozen=True)
class ImageCopy:
    """A file copied out of another image into the dev stage."""

    # The [docker.<image>] pin - the Dockerfile names its stage after it, a
    # stage of its own so Dependabot bumps it.
    image: str
    source: str
    target: str


@dataclass(frozen=True)
class Port:
    """A port VS Code forwards to the host's localhost - devcontainer.json."""

    number: int
    # How VS Code's Ports view names it.
    label: str


@dataclass(frozen=True)
class Ignore:
    """A .gitignore pattern, with the comment that says what it ignores."""

    pattern: str
    comment: str


@dataclass(frozen=True, kw_only=True)
class Component:
    # Its answer in its category's question, its partial's name and what its
    # own files are gated on.
    name: str
    category: Category
    # The text copier shows for the choice.
    label: str

    # --- how it comes to be chosen -------------------------------------------
    # Components that come along with it, whether they were chosen or not -
    # the README names who needs them.
    requires: tuple[str, ...] = ()
    # Components it can't be combined with: the render fails, naming both.
    conflicts: tuple[str, ...] = ()
    # Chosen by itself when all of these are: a component name, or a category
    # (any of its components). Never offered - an integration of the others,
    # with a spec and partial of its own.
    selected_with: tuple[str, ...] = ()
    # Whether it has a starter example: src/<package>/examples/<name>/ and
    # tests/examples/test_<name>_example.py, behind the include_examples
    # question.
    example: bool = False
    # copier.yml questions about it alone, asked only when it is chosen: each
    # one's `when:` is `'<question>' in component_stack(components).questions`
    # - shared files never name a component. Its own files and partial read
    # the answer; unasked, it keeps its default.
    questions: tuple[str, ...] = ()

    # --- what it adds ----------------------------------------------------------
    # Sets from ../dependencies/package_sets.toml, any group of them.
    package_sets: tuple[str, ...] = ()
    # Debian packages for the dev stage - one apt-get layer for all of them.
    apt_packages: tuple[str, ...] = ()
    image_copies: tuple[ImageCopy, ...] = ()
    service: Service | None = None
    service_image: ServiceImage | None = None
    # Its console script's target, `{package}` standing for the package name:
    # pyproject.toml's [project.scripts] of a distributable package. One
    # component at most - the script is named after the project.
    console_script: str | None = None
    # Named volumes on the workspace service, by name (the project acronym
    # goes in front): what must survive a rebuild, like a login. Each path is
    # relative to DEV_USER's home - where a tool keeps that - so the
    # Dockerfile can create its mount point owned by that user.
    named_volumes: Mapping[str, str] = field(default_factory=dict)
    # Anonymous volumes on the workspace service, by path under /workspace:
    # what it generates that must not sync back to the host, like a cache.
    anonymous_volumes: tuple[str, ...] = ()
    # As devcontainer.json's `extensions` names them - published by the
    # tool's own vendor, never a community wrapper.
    vscode_extensions: tuple[str, ...] = ()
    ports: tuple[Port, ...] = ()
    gitignore: tuple[Ignore, ...] = ()


# The macros a component's partial may define - each an extension point a
# shared template renders for every chosen component that has it, in the
# catalog's order. All imported `with context`, so they see the answers.
MACROS: Mapping[str, str] = {
    # docker-compose.yml
    "workspace_env": (
        "(host, credential) The workspace service's environment. A component "
        "with a service gets it in CI's test job too: `host` is where the "
        "service is reached, `credential(name)` spells a .devcontainer/.env "
        "variable the way that file needs it."
    ),
    "service_env": "(credential) Its service's environment: compose and CI.",
    "workspace_security_opt": (
        "Entries of the workspace service's security_opt, after "
        "no-new-privileges - a seccomp profile, at most one component's."
    ),
    "service_keys": (
        "Its service's comments, and the compose keys CI's service containers "
        "can't have (`command`)."
    ),
    # .devcontainer/.env.example
    "env_example": "The variables it reads from .devcontainer/.env.",
    # .devcontainer/Dockerfile
    "runtime_steps": "The `runtime` stage, which the dev and service stages build on.",
    "dev_steps": "The dev stage, after the tools.",
    "service_steps": "The service stage, before it drops root.",
    # .github/workflows/ci.yml
    "ci_test_setup": "The test job's steps before pytest.",
    "ci_image_checks": "The image job's checks of the production image.",
    # .github/dependabot.yml
    "dependabot_note": "The header comment: why a pin needs no entry of its own.",
    "upgrade_note": "Why Dependabot leaves its service's major alone.",
    # README.md
    "readme_development": "A paragraph under Development.",
    "readme_commands": "Rows of the command table.",
    "readme_security_note": "Sentences after the one on what the devcontainer can reach.",
    "readme_row": "Its row in its category's table.",
    "readme_note": "Text under its category's table - no headings.",
    "readme_section": "A section of its own, after the categories' sections.",
    # AGENTS.md
    "agents_section": "A section of its own.",
    # pyproject.toml
    "mypy_overrides": "[[tool.mypy.overrides]] tables: what strict mypy can't check.",
    "ruff_per_file_ignores": (
        "Entries of [tool.ruff.lint.per-file-ignores]: the rules its own "
        "files' format breaks by design."
    ),
}

# The macros every offered component of a category must define - the
# README's table for the category has a row per component.
REQUIRED_MACROS: Mapping[Category, frozenset[str]] = {
    Category.DATABASES: frozenset({"workspace_env", "readme_row"}),
    Category.DATAFRAMES: frozenset({"readme_row"}),
    Category.WEB_AUTOMATION: frozenset({"readme_row"}),
}
