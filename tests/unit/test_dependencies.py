"""Unit tests for the dependency catalog - package_sets.toml and dependencies()."""

import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest
from future_package.dependencies import catalog
from future_package.dependencies.catalog import (
    DATASOURCES,
    CatalogError,
    Ecosystem,
    Package,
    Requirement,
)
from future_package.pins import catalog as pins_catalog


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


def test_copier_choices_come_from_the_catalog() -> None:
    assert catalog.package_set_choices() == {
        "Essential - the toolchain the project needs": "essential",
        "All - essential plus optional extras": "all",
    }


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
        label = "Base"
        python.runtime = ["pydantic"]
        python.dev = ["pytest"]

        [sets.web]
        label = "Web"
        extends = ["base"]
        python.runtime = ["pydantic[email]", "fastapi"]

        [sets.data]
        label = "Data"
        extends = ["base"]
        python.runtime = ["pydantic[dotenv]"]
        npm.dev = ["prettier"]

        [sets.full]
        label = "Full"
        extends = ["web", "data"]

        [notes.python]
        fastapi = "web framework"
        """,
    )
    loaded = catalog.load_catalog(path)
    assert loaded.choices() == {
        "Base": "base",
        "Web": "web",
        "Data": "data",
        "Full": "full",
    }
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
    with pytest.raises(ValueError, match="unknown package_set 'nope'"):
        loaded.packages(["base", "nope"])


def test_building_blocks_are_merged_but_not_offered(tmp_path: Path) -> None:
    # A set without a label: the questionnaire skips it, but it merges with
    # the chosen set like any other - its extras included.
    path = write_sets(
        tmp_path,
        """
        [sets.essential]
        label = "Essential"
        python.runtime = ["pydantic"]

        [sets.web]
        python.runtime = ["pydantic[email]", "fastapi"]
        python.dev = ["httpx"]
        """,
    )
    loaded = catalog.load_catalog(path)
    assert loaded.choices() == {"Essential": "essential"}
    merged = loaded.packages(["web", "essential"])[Ecosystem.PYTHON]
    assert merged["runtime"] == [Package("fastapi"), Package("pydantic", ("email",))]
    assert merged["dev"] == [Package("httpx")]


def test_a_runtime_package_is_not_repeated_in_dev(tmp_path: Path) -> None:
    path = write_sets(
        tmp_path,
        """
        [sets.base]
        label = "Base"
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


def test_shipped_building_blocks_are_not_offered() -> None:
    sets = catalog.catalog().sets
    assert {"packaging", "fastapi"} <= set(sets)
    assert not {"packaging", "fastapi"} & set(catalog.package_set_choices().values())


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ("[other]\n", "unknown top-level keys"),
        ("", "offers no set to choose"),
        ('[sets.a]\npython.dev = ["x"]\n', "offers no set to choose"),
        ("sets = 1\n", "sets must be a table"),
        ('[sets.a]\nlabel = ""\n', "sets.a.label must be a non-empty string"),
        ("[sets.a]\nlabel = 1\n", "sets.a.label must be a non-empty string"),
        ('[sets.a]\nlabel = "A"\nextends = "b"\n', "sets.a.extends must be a list"),
        ('[sets.a]\nlabel = "A"\nrust.dev = ["x"]\n', "unknown ecosystem 'rust'"),
        ('[sets.a]\nlabel = "A"\npython = ["x"]\n', "sets.a.python must be a table"),
        ('[sets.a]\nlabel = "A"\npython.docs = ["x"]\n', "unknown group 'docs'"),
        ('[sets.a]\nlabel = "A"\npython.dev = [1]\n', "must be a list of strings"),
        ('[sets.a]\nlabel = "A"\nnpm.dev = ["x[y]"]\n', "npm packages have no extras"),
        ('[sets.a]\nlabel = "A"\nextends = ["b"]\n', "extends unknown set 'b'"),
        (
            (
                '[sets.a]\nlabel = "A"\nextends = ["b"]\n'
                '[sets.b]\nlabel = "B"\nextends = ["a"]\n'
            ),
            "cycle: a -> b -> a",
        ),
        (
            '[sets.a]\nlabel = "A"\n[notes.python]\nx = 1\n',
            "notes.python.x must be a string",
        ),
        ('[sets.a]\nlabel = "A"\n[notes.go]\nx = "y"\n', "unknown ecosystem 'go'"),
        ('[sets.a]\nlabel = "A"\n[allow_scripts]\nnpm = "x"\n', "must be a list"),
        (
            '[sets.a]\nlabel = "A"\npython.dev = ["x"]\n[allow_scripts]\npython = ["x"]\n',
            "python has no install scripts to allow",
        ),
        (
            '[sets.a]\nlabel = "A"\nnpm.dev = ["x"]\n[allow_scripts]\nnpm = ["x", "y"]\n',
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


def test_all_adds_the_extras_to_essential() -> None:
    essential = catalog.dependencies(("essential",), "minimum")
    every = catalog.dependencies(("all",), "minimum")
    assert "pyjokes" not in names(essential["python"]["dev"])
    assert sorted([*names(essential["python"]["dev"]), "pyjokes"]) == names(
        every["python"]["dev"]
    )
    assert names(every["npm"]["dev"]) == ["is-odd", *names(essential["npm"]["dev"])]


def use_pins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: str) -> None:
    path = tmp_path / "pins.toml"
    path.write_text(textwrap.dedent(body))
    monkeypatch.setattr(catalog, "pins", lambda: pins_catalog.load_pins(path))


def test_missing_pin_names_the_fix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use_pins(monkeypatch, tmp_path, "[pypi]\n[npm]\n")
    with pytest.raises(
        CatalogError, match=r"npm is-odd.*run scripts/update_cached_versions"
    ):
        catalog.dependencies(("all",), "minimum")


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
        label = "Essential"
        npm.dev = ["prettier", "is-odd"]

        [allow_scripts]
        npm = ["is-odd"]
        """,
    )
    assert catalog.load_catalog(path).allow_scripts == {
        Ecosystem.PYTHON: frozenset(),
        Ecosystem.NPM: frozenset({"is-odd"}),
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
    with pytest.raises(ValueError, match="unknown package_set 'some'"):
        catalog.dependencies(("some",), "minimum")
    with pytest.raises(ValueError, match="unknown version_constraint 'exact'"):
        catalog.dependencies(("all",), "exact")
