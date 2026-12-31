# A component is a spec (a Component in a category module) plus an optional
# partial, templates/_partials/components/<name>.jinja, defining MACROS - see
# docs/architecture/components.md.
#
# Derived from the specs, never declared: the workspace's depends_on, CI's
# service containers, Dependabot's docker-compose entry and its hold on each
# stateful service's major, the compose `volumes:` list and the
# include_examples question.

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final


@dataclass(frozen=True)
class DevUser:
    """The devcontainer's non-root user - see docs/architecture/devcontainer.md."""

    name: str
    uid: int

    @property
    def home(self) -> str:
        return f"/home/{self.name}"


DEV_USER: Final = DevUser("dev", 1000)


class Category(StrEnum):
    """
    Where a component is offered: each asked category is a copier.yml question.

    APP is never asked: project types pick from it.
    """

    APP = "app"
    HARNESSES = "harnesses"
    DATABASES = "databases"
    OBJECT_STORAGE = "object_storage"
    WEB_AUTOMATION = "web_automation"
    NOTEBOOKS = "notebooks"
    DATAFRAMES = "dataframes"
    OBSERVABILITY = "observability"
    LAB = "lab"


# In the questionnaire's order.
ASKED: tuple[Category, ...] = (
    Category.HARNESSES,
    Category.DATABASES,
    Category.OBJECT_STORAGE,
    Category.WEB_AUTOMATION,
    Category.NOTEBOOKS,
    Category.DATAFRAMES,
    Category.OBSERVABILITY,
    Category.LAB,
)

# A category asked only once one of these (component or category names) is
# chosen. copier.yml's `when:` asks is_asked(); an answer given anyway
# (`--data`) fails the render.
ASKED_WITH: Mapping[Category, frozenset[str]] = {
    # Each reads data: Polars, pandas and PyArrow read s3:// paths too.
    Category.DATAFRAMES: frozenset(
        {Category.DATABASES, Category.NOTEBOOKS, Category.OBJECT_STORAGE}
    ),
    # Nothing to show without it - see docs/architecture/observability.md.
    Category.OBSERVABILITY: frozenset({"opentelemetry"}),
    # It runs the production image's telemetry - see
    # docs/architecture/observability.md.
    Category.LAB: frozenset({"opentelemetry"}),
}

# Categories answered with one component, not a list: their copier.yml question
# has `multiselect: false` and offers NO_CHOICE first. Two of their components
# would do the same job - two S3 servers serve one API. See "A category of
# alternatives is a single choice" in docs/architecture/components.md.
SINGLE_CHOICE: frozenset[Category] = frozenset({Category.OBJECT_STORAGE})
# A single-choice question's answer for "none of them" - no component may take
# the name.
NO_CHOICE: Final = "none"
NO_CHOICE_LABEL: Final = "None"


@dataclass(frozen=True)
class Service:
    """
    A container of its own: in compose, and as a CI service container unless dev_only.

    Its image is the [docker.<component>] pin in pins.toml.
    """

    port: int
    # Where its data volume mounts. None: no volume - the data goes when
    # compose recreates the container.
    data_path: str | None
    # Compose and CI both wrap it in double quotes, so it may hold neither
    # those nor backslashes; compose's `$$` comes from the template.
    healthcheck: str
    # A development convenience the code and tests never need: CI doesn't
    # start it and the workspace doesn't wait for it.
    dev_only: bool = False
    # Fixed settings of its own, wherever it runs - compose, CI, the labs. A
    # value a credential or a host decides goes in its partial's service_env.
    environment: Mapping[str, str] = field(default_factory=dict)
    # The project's own files mounted read-only into its compose service: the
    # path from the repository root -> where it mounts. Compose only: CI's
    # service containers start before the checkout, so its partial's
    # ci_test_setup must do without them.
    mounts: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ServiceImage:
    """What the Dockerfile's `service` stage runs - owned by one APP component at most."""

    # Exec form; `{package}` stands for the package name.
    command: tuple[str, ...]
    # ENTRYPOINT when true, else CMD so `docker run <image> <cmd>` overrides it.
    takes_arguments: bool = False
    port: int | None = None
    # For the README's `docker run` example.
    example_arguments: tuple[str, ...] = ()

    def argv(self, package_name: str) -> list[str]:
        """Return the command with the package name in place."""
        return [part.format(package=package_name) for part in self.command]

    @property
    def runs_once(self) -> bool:
        """
        Tell a run that ends from a server: a server listens on its port.

        Returns:
            bool: True without a port - a batch job, which the labs run as a
                Kubernetes Job and a `docker compose run`.
        """
        return self.port is None


@dataclass(frozen=True)
class ImageCopy:
    """A file copied out of another image into the dev stage."""

    # A [docker.<image>] pin; the Dockerfile names its stage after it.
    image: str
    source: str
    target: str


@dataclass(frozen=True)
class Port:
    """A port VS Code forwards to the host's localhost - devcontainer.json."""

    number: int
    label: str
    # The compose service it is on, when not the workspace: the component's
    # own, or that of a component it requires.
    service: str | None = None

    @property
    def forward(self) -> int | str:
        """The forwardPorts entry: `service:port` reaches another service."""
        return self.number if self.service is None else f"{self.service}:{self.number}"


# The .github/dependabot.yml entries a component's directory can join.
DEPENDABOT_ECOSYSTEMS: Final = ("docker", "docker-compose")


@dataclass(frozen=True)
class WatchedDirectory:
    """A directory of the component's own files that Dependabot also reads."""

    # A package-ecosystem .github/dependabot.yml has an entry for:
    # `docker` (Dockerfiles and Kubernetes manifests) or `docker-compose`.
    ecosystem: str
    # From the repository root, as Dependabot's `directories` takes it.
    directory: str
    # Its files also run the project's own image, built on the machine and in
    # no registry: Dependabot is told to leave it alone, or it would fail
    # looking it up.
    local_image: bool = False


@dataclass(frozen=True)
class Ignore:
    """A .gitignore pattern, with the comment that says what it ignores."""

    pattern: str
    comment: str


@dataclass(frozen=True, kw_only=True)
class Component:
    name: str
    category: Category
    label: str

    # Pulled in whether chosen or not.
    requires: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    # Never offered: chosen automatically when all of these triggers hold. A
    # trigger is a component or category name, or a set of them that holds
    # when any of its members does.
    selected_with: tuple[str | frozenset[str], ...] = ()
    # Has src/<package>/examples/<name>/, behind include_examples.
    example: bool = False
    # copier.yml questions asked only when it is chosen, via
    # `'<question>' in component_stack(components).questions`.
    questions: tuple[str, ...] = ()

    package_sets: tuple[str, ...] = ()
    # Debian packages for the dev stage only.
    apt_packages: tuple[str, ...] = ()
    image_copies: tuple[ImageCopy, ...] = ()
    service: Service | None = None
    service_image: ServiceImage | None = None
    # `{package}` stands for the package name. One component at most.
    console_script: str | None = None
    # Name -> path relative to DEV_USER's home, so the Dockerfile can create
    # the mount point owned by that user.
    named_volumes: Mapping[str, str] = field(default_factory=dict)
    # Paths under /workspace that must not sync back to the host.
    anonymous_volumes: tuple[str, ...] = ()
    # Published by the tool's own vendor only, never a community wrapper.
    vscode_extensions: tuple[str, ...] = ()
    ports: tuple[Port, ...] = ()
    gitignore: tuple[Ignore, ...] = ()
    # Its own files that pin images, joining the ecosystem's entry.
    dependabot: tuple[WatchedDirectory, ...] = ()
    # The stem of its starter Grafana dashboard and Prometheus alert rules,
    # observability/grafana/dashboards/<stem>.json and
    # observability/rules/<stem>.yaml - its own files, gated on its name. The
    # dev viewer and the labs provision every dashboard, the labs load every
    # rules file. See docs/architecture/observability.md.
    observability_starter: str | None = None


# The extension points a partial may define, rendered for every chosen
# component in catalog order. Imported `with context`, so they see the answers.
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
    "readme_row": "Its row in its category's table.",
    "readme_note": "Text under its category's table - no headings.",
    "readme_section": "A section of its own, after the categories' sections.",
    "readme_subsection": "A `###` section of its own under its category's heading.",
    "image_scan_note": (
        "Sentences after what the production image's scans fail on: what they "
        "can't see in its files."
    ),
    # docs/architecture/development.md
    "development_security_note": (
        "Sentences after the one on what the devcontainer can reach."
    ),
    # NOTICE
    "notice": "A paragraph crediting the third-party files it ships.",
    # AGENTS.md
    "agents_section": "A section of its own.",
    # src/<package>/starter_sample.py
    "starter_sample_users": (
        "Markdown list items: its files that use the starter code, and what to "
        "do with them when the starter code is deleted."
    ),
    # pyproject.toml
    "mypy_overrides": "[[tool.mypy.overrides]] tables: what strict mypy can't check.",
    "ruff_per_file_ignores": (
        "Entries of [tool.ruff.lint.per-file-ignores]: the rules its own "
        "files' format breaks by design."
    ),
}

REQUIRED_MACROS: Mapping[Category, frozenset[str]] = {
    Category.DATABASES: frozenset({"workspace_env", "readme_row"}),
    Category.DATAFRAMES: frozenset({"readme_row"}),
    Category.WEB_AUTOMATION: frozenset({"readme_row"}),
}
