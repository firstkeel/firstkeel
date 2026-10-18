# The packages a generated project depends on - the single list both
# pyproject.toml and package.json are rendered from. The lockfiles are not
# templates: copier.yml's _tasks generate them from those two files after
# rendering, so whatever ends up here is locked consistently.

from dataclasses import dataclass

from future_package.dependencies.registry import (
    get_latest_npm_version,
    get_latest_pypi_version,
)

# The `package_set` answers. Each set includes every set before it, so "all"
# is "essential" plus the packages marked "all".
PACKAGE_SETS = ("essential", "all")
# The `dependency_versions` answers.
MINIMUM = "minimum"
LATEST_FIXED = "latest-fixed"


@dataclass(frozen=True)
class Package:
    name: str
    # The floor rendered for the "minimum" answer: a release known to work.
    # The lockfile pins the newest release that satisfies it.
    minimum: str
    package_set: str = "essential"
    extras: tuple[str, ...] = ()
    # Rendered on its own line above the entry. pyproject.toml only - JSON
    # has no comments.
    comment: str | None = None


@dataclass(frozen=True)
class Requirement:
    """A package as the manifest spells it: `name` then `version`."""

    # With extras for Python, e.g. `pydantic[email]`.
    name: str
    # The full specifier: `>=2.13.4` / `==2.13.4` (Python), `^3.9.6` / `3.9.6` (npm).
    version: str
    comment: str | None = None


# pyproject.toml, keyed by where the template renders the group:
# "runtime" is [project.dependencies], the rest are [dependency-groups].
PYTHON: dict[str, tuple[Package, ...]] = {
    "runtime": (Package("pydantic", "2.13.4", extras=("email",)),),
    "lint": (
        Package("codespell", "2.4.2"),
        Package("ruff", "0.16.0"),
        Package(
            "pip-audit",
            "2.9.0",
            comment="pip-audit checks the locked python packages against known-CVE databases",
        ),
        Package(
            "zizmor",
            "1.28.0",
            comment="zizmor lints the GitHub Actions workflows for security footguns",
        ),
    ),
    # Rendered for a distributable package only.
    "release": (
        Package(
            "twine",
            "6.2.0",
            comment="twine supports manual uploads to a package index.",
        ),
    ),
    "dev": (
        Package("hypothesis", "6.165.2"),
        Package("mypy", "2.2.0"),
        Package("pytest", "9.1.1"),
        Package("pytest-cov", "7.0.0"),
        Package("pyyaml", "6.0.3"),
        Package("types-pyyaml", "6.0.12"),
        Package(
            "pyjokes",
            "0.8.3",
            package_set="all",
            comment="Example of an `all`-only package: one-liner programmer jokes",
        ),
    ),
}

# package.json's devDependencies. Alphabetical, the order npm itself writes.
NPM: tuple[Package, ...] = (
    # Example of an `all`-only package: tells you whether a number is odd.
    Package("is-odd", "3.0.1", package_set="all"),
    Package("markdownlint-cli2", "0.23.2"),
    Package("prettier", "3.9.6"),
)


def _selected(packages: tuple[Package, ...], package_set: str) -> list[Package]:
    if package_set not in PACKAGE_SETS:
        raise ValueError(f"unknown package_set {package_set!r}")
    included = PACKAGE_SETS[: PACKAGE_SETS.index(package_set) + 1]
    return [package for package in packages if package.package_set in included]


def _check_versions(versions: str) -> None:
    if versions not in (MINIMUM, LATEST_FIXED):
        raise ValueError(f"unknown dependency_versions {versions!r}")


def python_requirements(
    group: str, package_set: str, versions: str
) -> list[Requirement]:
    """
    List one pyproject.toml group's requirements for the given answers.

    "minimum" renders the catalog's floor (`>=`); "latest-fixed" pins the
    newest PyPI release exactly (`==`), looked up over the network.

    Returns:
        list[Requirement]: The group's requirements, in catalog order.
    """
    _check_versions(versions)
    requirements = []
    for package in _selected(PYTHON[group], package_set):
        extras = f"[{','.join(package.extras)}]" if package.extras else ""
        version = (
            f">={package.minimum}"
            if versions == MINIMUM
            else f"=={get_latest_pypi_version(package.name)}"
        )
        requirements.append(
            Requirement(f"{package.name}{extras}", version, package.comment)
        )
    return requirements


def npm_requirements(package_set: str, versions: str) -> list[Requirement]:
    """
    List package.json's devDependencies for the given answers.

    "minimum" renders the catalog's floor as a caret range (`^`, npm's
    default); "latest-fixed" pins the `latest` dist-tag exactly, looked up
    over the network.

    Returns:
        list[Requirement]: The devDependencies, in catalog order.
    """
    _check_versions(versions)
    return [
        Requirement(
            package.name,
            f"^{package.minimum}"
            if versions == MINIMUM
            else get_latest_npm_version(package.name),
        )
        for package in _selected(NPM, package_set)
    ]
