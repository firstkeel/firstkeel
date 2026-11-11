"""Unit tests for the dependency catalog - package_sets.toml and dependencies()."""

import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from blueprint_kit.dependencies import catalog
from blueprint_kit.dependencies.catalog import (
    DATASOURCES,
    CatalogError,
    Ecosystem,
    Package,
    Requirement,
)
from blueprint_kit.pins import catalog as pins_catalog


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (catalog.catalog, catalog.dependencies, pins_catalog.pins)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def pinned(ecosystem: Ecosystem) -> dict[str, str]:
    """Read the shipped pins' versions - never hard-coded, so a refresh doesn't break the tests."""
    return {
        key: pins_catalog.settled(pin)[0]
        for key, pin in pins_catalog.load_pins()[DATASOURCES[ecosystem]].items()
    }


# --- package_sets.toml --------------------------------------------------------


def write_sets(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "package_sets.toml"
    path.write_text(textwrap.dedent(body))
    return path


def test_shipped_catalog_is_consistent() -> None:
    # Every package a set names has a pin (else dependencies() can't render
    # it - run scripts/update_cached_versions), [pypi] and [npm] pin nothing
    # else, and every note belongs to a package some set names.
    shipped = catalog.load_catalog()
    names = shipped.names()
    assert {e: set(pinned(e)) for e in Ecosystem} == names
    for ecosystem, notes in shipped.notes.items():
        assert set(notes) <= names[ecosystem], ecosystem


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("ruff", Package("ruff")),
        ("pydantic[email]", Package("pydantic", ("email",))),
        ("uvicorn[standard,b,standard]", Package("uvicorn", ("b", "standard"))),
        ("@scope/tool", Package("@scope/tool")),
    ],
)
def test_package_parse(spec: str, expected: Package) -> None:
    assert Package.parse(spec) == expected
    assert Package.parse(str(expected)) == expected


@pytest.mark.parametrize(
    "spec", ["ruff>=0.1", "ruff==1", "prettier@3", "pydantic[]", "", "a b"]
)
def test_package_parse_rejects_versions_and_junk(spec: str) -> None:
    with pytest.raises(CatalogError, match="malformed package"):
        Package.parse(spec)


def test_sets_extend_and_merge(tmp_path: Path) -> None:
    # A diamond: web and data both extend base, full extends both.
    path = write_sets(
        tmp_path,
        """
        [sets.base]
        python.runtime = ["pydantic"]
        python.dev = ["pytest"]

        [sets.web]
        extends = ["base"]
        python.runtime = ["pydantic[email]", "fastapi"]

        [sets.data]
        extends = ["base"]
        python.runtime = ["pydantic[dotenv]"]
        npm.dev = ["prettier"]

        [sets.full]
        extends = ["web", "data"]

        [notes.python]
        fastapi = "web framework"
        """,
    )
    loaded = catalog.load_catalog(path)
    full = loaded.packages(["full"])
    assert full[Ecosystem.PYTHON] == {
        "runtime": [Package("fastapi"), Package("pydantic", ("dotenv", "email"))],
        "build": [],
        "lint": [],
        "release": [],
        "dev": [Package("pytest")],
    }
    assert full[Ecosystem.NPM] == {"dev": [Package("prettier")], "agents": []}
    assert loaded.packages(["base"])[Ecosystem.NPM] == {"dev": [], "agents": []}
    assert loaded.names() == {
        Ecosystem.PYTHON: {"pydantic", "pytest", "fastapi"},
        Ecosystem.NPM: {"prettier"},
    }
    assert loaded.notes[Ecosystem.PYTHON] == {"fastapi": "web framework"}
    with pytest.raises(ValueError, match="unknown package set 'nope'"):
        loaded.packages(["base", "nope"])


def test_a_runtime_package_is_not_repeated_in_dev(tmp_path: Path) -> None:
    path = write_sets(
        tmp_path,
        """
        [sets.base]
        python.dev = ["one[dev]", "two"]

        [sets.runtime]
        python.runtime = ["one[prod]"]
        """,
    )
    packages = catalog.load_catalog(path).packages(["base", "runtime"])
    python = packages[Ecosystem.PYTHON]
    # Its extras stay: runtime is what dev gets too.
    assert python["runtime"] == [Package("one", ("dev", "prod"))]
    assert python["dev"] == [Package("two")]


def test_shipped_catalog_has_the_essential_set() -> None:
    assert catalog.ESSENTIAL in catalog.catalog().sets


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ("[other]\n", "unknown top-level keys"),
        ("sets = 1\n", "sets must be a table"),
        # Nothing offers a set as a choice, so a set has no label.
        ('[sets.a]\nlabel = "A"\n', "unknown ecosystem 'label'"),
        ('[sets.a]\nextends = "b"\n', "sets.a.extends must be a list"),
        ('[sets.a]\nrust.dev = ["x"]\n', "unknown ecosystem 'rust'"),
        ('[sets.a]\npython = ["x"]\n', "sets.a.python must be a table"),
        ('[sets.a]\npython.docs = ["x"]\n', "unknown group 'docs'"),
        ("[sets.a]\npython.dev = [1]\n", "must be a list of strings"),
        ('[sets.a]\nnpm.dev = ["x[y]"]\n', "npm packages have no extras"),
        ('[sets.a]\nextends = ["b"]\n', "extends unknown set 'b'"),
        (
            ('[sets.a]\nextends = ["b"]\n[sets.b]\nextends = ["a"]\n'),
            "cycle: a -> b -> a",
        ),
        (
            "[sets.a]\n[notes.python]\nx = 1\n",
            "notes.python.x must be a string",
        ),
        ('[sets.a]\n[notes.go]\nx = "y"\n', "unknown ecosystem 'go'"),
        ('[sets.a]\n[allow_scripts]\nnpm = "x"\n', "must be a list"),
        (
            '[sets.a]\npython.dev = ["x"]\n[allow_scripts]\npython = ["x"]\n',
            "python has no install scripts to allow",
        ),
        (
            '[sets.a]\nnpm.dev = ["x"]\n[allow_scripts]\nnpm = ["x", "y"]\n',
            "allow_scripts.npm names packages no set uses: y",
        ),
    ],
)
def test_malformed_catalog_is_rejected(tmp_path: Path, body: str, error: str) -> None:
    with pytest.raises(CatalogError, match=error):
        catalog.load_catalog(write_sets(tmp_path, body))


# --- dependencies() -----------------------------------------------------------


def names(requirements: tuple[Requirement, ...]) -> list[str]:
    return [requirement.name for requirement in requirements]


def test_minimum_renders_floors() -> None:
    python, npm = (pinned(e) for e in Ecosystem)
    deps = catalog.dependencies(("essential",), "minimum")
    assert deps["python"]["runtime"] == (
        Requirement("pydantic[email]", f">={python['pydantic']}"),
    )
    lint = {requirement.name: requirement for requirement in deps["python"]["lint"]}
    assert lint["pip-audit"] == Requirement(
        "pip-audit",
        f">={python['pip-audit']}",
        "pip-audit checks the locked python packages against known-CVE databases",
    )
    assert deps["npm"]["dev"] == (Requirement("prettier", f"^{npm['prettier']}"),)


def test_fixed_pins_the_pinned_versions() -> None:
    python, npm = (pinned(e) for e in Ecosystem)
    deps = catalog.dependencies(("essential",), "fixed")
    assert deps["python"]["runtime"] == (
        Requirement("pydantic[email]", f"=={python['pydantic']}"),
    )
    assert deps["npm"]["dev"][0] == Requirement("prettier", npm["prettier"])


def use_pins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: str) -> None:
    path = tmp_path / "pins.toml"
    path.write_text(textwrap.dedent(body))
    monkeypatch.setattr(catalog, "pins", lambda: pins_catalog.load_pins(path))


def test_missing_pin_names_the_fix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use_pins(monkeypatch, tmp_path, "[pypi]\n[npm]\n")
    with pytest.raises(
        CatalogError, match=r"npm prettier.*run scripts/update_cached_versions"
    ):
        catalog.dependencies(("essential",), "minimum")


def test_pin_without_a_version_names_the_fix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use_pins(
        monkeypatch,
        tmp_path,
        """
        [pypi]
        duckdb = {}
        """,
    )
    with pytest.raises(
        pins_catalog.PinsError,
        match=r"pypi\.duckdb has no version yet - run scripts/update_cached_versions",
    ):
        catalog.dependencies(("duckdb",), "minimum")


def test_requirement_names_the_pinned_package(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A set names a pin by its key; the manifest names the package it pins.
    use_pins(
        monkeypatch,
        tmp_path,
        r"""
        [pypi]
        fastapi = { package = "fastapi-slim", version = "1.0.0" }
        httpx2 = { version = "2.0.0" }
        uvicorn = { track = '0\.\d+\.\d+', version = "0.5.0" }
        """,
    )
    deps = catalog.dependencies(("fastapi",), "fixed")
    assert deps["python"]["runtime"] == (
        Requirement("fastapi-slim", "==1.0.0"),
        Requirement(
            "uvicorn[standard]",
            "==0.5.0",
            "uvicorn is the ASGI server that runs the FastAPI app",
        ),
    )


def test_allow_scripts_marks_only_the_named_packages(tmp_path: Path) -> None:
    path = write_sets(
        tmp_path,
        """
        [sets.essential]
        npm.dev = ["prettier", "esbuild"]

        [allow_scripts]
        npm = ["esbuild"]
        """,
    )
    assert catalog.load_catalog(path).allow_scripts == {
        Ecosystem.PYTHON: frozenset(),
        Ecosystem.NPM: frozenset({"esbuild"}),
    }


def test_shipped_install_scripts_reach_the_requirements() -> None:
    deps = catalog.dependencies(("essential", "claude_code", "opencode"), "minimum")
    allowed = {r.name for r in deps["npm"]["agents"] if r.allow_scripts}
    assert allowed == {"@anthropic-ai/claude-code", "@opencode/cli"}
    assert not any(r.allow_scripts for r in deps["npm"]["dev"])
    assert not any(r.allow_scripts for group in deps["python"].values() for r in group)


def test_several_sets_are_resolved_together() -> None:
    deps = catalog.dependencies(("fastapi", "essential"), "minimum")
    runtime = names(deps["python"]["runtime"])
    assert runtime == ["fastapi", "pydantic[email]", "uvicorn[standard]"]
    assert "httpx2" in names(deps["python"]["dev"])
    assert not deps["python"]["build"]


def test_unknown_answers_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown package set 'some'"):
        catalog.dependencies(("some",), "minimum")
    with pytest.raises(ValueError, match="unknown version_constraint 'exact'"):
        catalog.dependencies(("essential",), "exact")
