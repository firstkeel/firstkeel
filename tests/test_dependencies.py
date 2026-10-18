"""Unit tests for the dependency catalog, version lookups and refresh, network faked."""

import json
import textwrap
from collections.abc import Iterator
from contextlib import AbstractContextManager, nullcontext
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest
from future_package.dependencies import catalog, refresh, registry
from future_package.dependencies.catalog import (
    CatalogError,
    Ecosystem,
    Package,
    Requirement,
)

Response = AbstractContextManager[SimpleNamespace]


def reply(payload: object) -> Response:
    """Build a urlopen() result: a context manager around a JSON response."""
    body = json.dumps(payload).encode()
    return nullcontext(SimpleNamespace(read=lambda: body))


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (
        registry.get_latest_pypi_version,
        registry.get_latest_npm_version,
        catalog.catalog,
        catalog.dependencies,
    )
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def install(
    monkeypatch: pytest.MonkeyPatch, *replies: Response | Exception
) -> list[Request]:
    """Stand in for urlopen: replay the queued replies, return the requests made."""
    queue, requests = list(replies), []

    def urlopen(request: Request, timeout: float) -> Response:
        assert timeout == registry.TIMEOUT_SECONDS
        requests.append(request)
        result = queue.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(registry, "urlopen", urlopen)
    return requests


# --- registry -----------------------------------------------------------------


def test_pypi_version(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = install(monkeypatch, reply({"info": {"version": "2.13.4"}}))
    assert registry.get_latest_pypi_version("pydantic") == "2.13.4"
    (request,) = requests
    assert request.full_url == "https://pypi.org/pypi/pydantic/json"
    assert request.get_header("Accept") == "application/json"


@pytest.mark.parametrize(
    ("name", "url"),
    [
        ("prettier", "https://registry.npmjs.org/prettier/latest"),
        ("@scope/tool", "https://registry.npmjs.org/@scope%2Ftool/latest"),
    ],
)
def test_npm_version(monkeypatch: pytest.MonkeyPatch, name: str, url: str) -> None:
    requests = install(monkeypatch, reply({"version": "3.9.6"}))
    assert registry.get_latest_npm_version(name) == "3.9.6"
    assert requests[0].full_url == url


def test_lookup_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = install(monkeypatch, reply({"version": "1.0.0"}))
    registry.get_latest_npm_version("prettier")
    assert registry.get_latest_npm_version("prettier") == "1.0.0"
    assert len(requests) == 1


@pytest.mark.parametrize(
    "failure",
    [
        URLError("offline"),
        HTTPError("https://pypi.org", 404, "Not Found", Message(), None),
        TimeoutError("slow"),
        nullcontext(SimpleNamespace(read=lambda: b"not json")),
        reply({"unexpected": "shape"}),
        reply(["not", "an", "object"]),
    ],
)
def test_unreachable_or_malformed_registry_raises(
    monkeypatch: pytest.MonkeyPatch, failure: Response | Exception
) -> None:
    install(monkeypatch, failure)
    with pytest.raises(registry.VersionLookupError, match="answer version_source"):
        registry.get_latest_pypi_version("pydantic")


@pytest.mark.parametrize("version", [None, 2, "", "1.0\n", '1.0"', "latest"])
def test_unusable_version_raises(
    monkeypatch: pytest.MonkeyPatch, version: object
) -> None:
    install(monkeypatch, reply({"version": version}))
    with pytest.raises(registry.VersionLookupError, match="no usable version"):
        registry.get_latest_npm_version("prettier")


# --- package_sets.toml --------------------------------------------------------


def write_sets(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "package_sets.toml"
    path.write_text(textwrap.dedent(body))
    return path


def test_shipped_catalog_is_consistent() -> None:
    # Every package a set names has a cached version (else `cached` can't
    # render it - run scripts/update_cached_versions), the cache holds nothing
    # else, and every note belongs to a package some set names.
    shipped = catalog.load_catalog()
    names = shipped.names()
    assert {e: set(v) for e, v in catalog.load_cached_versions().items()} == names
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
        "lint": [],
        "release": [],
        "dev": [Package("pytest")],
    }
    assert full[Ecosystem.NPM] == {"dev": [Package("prettier")]}
    assert loaded.packages(["base"])[Ecosystem.NPM] == {"dev": []}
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
    ],
)
def test_malformed_catalog_is_rejected(tmp_path: Path, body: str, error: str) -> None:
    with pytest.raises(CatalogError, match=error):
        catalog.load_catalog(write_sets(tmp_path, body))


# --- cached_versions.json -----------------------------------------------------


def test_cached_versions_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "cached_versions.json"
    versions = {
        Ecosystem.PYTHON: {"ruff": "1.0.0", "mypy": "2.0.0"},
        Ecosystem.NPM: {"prettier": "3.0.0"},
    }
    catalog.dump_cached_versions(versions, path)
    assert catalog.load_cached_versions(path) == versions
    # Sorted, so a refresh diffs cleanly.
    assert path.read_text().index('"mypy"') < path.read_text().index('"ruff"')
    assert path.read_text().endswith("}\n")


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ([], "must be a table"),
        ({"python": []}, "python must be a table"),
        ({"python": {"ruff": 1}}, "python.ruff must be a string"),
        ({"go": {}}, "unknown ecosystem 'go'"),
    ],
)
def test_malformed_cached_versions_are_rejected(
    tmp_path: Path, payload: object, error: str
) -> None:
    path = tmp_path / "cached_versions.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(CatalogError, match=error):
        catalog.load_cached_versions(path)


# --- dependencies() -----------------------------------------------------------


def fake_latest(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Answer every registry lookup with a fixed version, recording the names."""
    asked: list[str] = []

    def lookup(version: str) -> object:
        def latest(name: str) -> str:
            asked.append(name)
            return version

        return latest

    monkeypatch.setattr(catalog, "get_latest_pypi_version", lookup("9.9.9"))
    monkeypatch.setattr(catalog, "get_latest_npm_version", lookup("8.8.8"))
    return asked


def names(requirements: tuple[Requirement, ...]) -> list[str]:
    return [requirement.name for requirement in requirements]


def test_cached_minimum_renders_floors() -> None:
    # Versions read from the shipped cache, so a refresh doesn't break this.
    python, npm = (catalog.load_cached_versions()[e] for e in Ecosystem)
    deps = catalog.dependencies(("essential",), "cached", "minimum")
    assert deps["python"]["runtime"] == (
        Requirement("pydantic[email]", f">={python['pydantic']}"),
    )
    assert deps["python"]["lint"][1] == Requirement(
        "pip-audit",
        f">={python['pip-audit']}",
        "pip-audit checks the locked python packages against known-CVE databases",
    )
    assert deps["npm"]["dev"] == (
        Requirement("markdownlint-cli2", f"^{npm['markdownlint-cli2']}"),
        Requirement("prettier", f"^{npm['prettier']}"),
    )


def test_cached_fixed_pins_the_cached_versions() -> None:
    python, npm = (catalog.load_cached_versions()[e] for e in Ecosystem)
    deps = catalog.dependencies(("essential",), "cached", "fixed")
    assert deps["python"]["runtime"] == (
        Requirement("pydantic[email]", f"=={python['pydantic']}"),
    )
    assert deps["npm"]["dev"][1] == Requirement("prettier", npm["prettier"])


def test_all_adds_the_extras_to_essential() -> None:
    essential = catalog.dependencies(("essential",), "cached", "minimum")
    every = catalog.dependencies(("all",), "cached", "minimum")
    assert "pyjokes" not in names(essential["python"]["dev"])
    assert sorted([*names(essential["python"]["dev"]), "pyjokes"]) == names(
        every["python"]["dev"]
    )
    assert names(every["npm"]["dev"]) == ["is-odd", *names(essential["npm"]["dev"])]


@pytest.mark.parametrize(
    ("constraint", "python", "npm"),
    [("minimum", ">=9.9.9", "^8.8.8"), ("fixed", "==9.9.9", "8.8.8")],
)
def test_latest_looks_every_package_up_once(
    monkeypatch: pytest.MonkeyPatch, constraint: str, python: str, npm: str
) -> None:
    asked = fake_latest(monkeypatch)
    deps = catalog.dependencies(("all",), "latest", constraint)
    assert deps["python"]["runtime"] == (Requirement("pydantic[email]", python),)
    assert {r.version for r in deps["npm"]["dev"]} == {npm}
    # Asked once per package, and only for the packages the set uses.
    selected = catalog.catalog().packages(["all"])
    expected = sorted(
        p.name
        for groups in selected.values()
        for group in groups.values()
        for p in group
    )
    assert sorted(asked) == expected
    # Cached per answers: rendering another group asks nothing new.
    catalog.dependencies(("all",), "latest", constraint)
    assert len(asked) == len(expected)


def test_latest_lookup_failure_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    def offline(name: str) -> str:
        raise registry.VersionLookupError(name)

    monkeypatch.setattr(catalog, "get_latest_pypi_version", offline)
    monkeypatch.setattr(catalog, "get_latest_npm_version", offline)
    with pytest.raises(registry.VersionLookupError):
        catalog.dependencies(("essential",), "latest", "fixed")


def test_latest_versions_of_nothing_asks_nothing() -> None:
    assert catalog.latest_versions({}) == {Ecosystem.PYTHON: {}, Ecosystem.NPM: {}}


def test_missing_cached_version_names_the_fix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "cached_versions.json"
    path.write_text('{"python": {}, "npm": {}}')
    load = catalog.load_cached_versions
    monkeypatch.setattr(catalog, "load_cached_versions", lambda: load(path))
    with pytest.raises(
        CatalogError, match=r"npm is-odd.*run scripts/update_cached_versions"
    ):
        catalog.dependencies(("all",), "cached", "minimum")


def test_several_sets_are_resolved_together() -> None:
    deps = catalog.dependencies(("fastapi", "essential"), "cached", "minimum")
    runtime = names(deps["python"]["runtime"])
    assert runtime == ["fastapi", "pydantic[email]", "uvicorn[standard]"]
    assert "httpx2" in names(deps["python"]["dev"])
    assert "twine" not in names(deps["python"]["release"])


def test_unknown_answers_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown package_set 'some'"):
        catalog.dependencies(("some",), "cached", "minimum")
    with pytest.raises(ValueError, match="unknown version_source 'newest'"):
        catalog.dependencies(("all",), "newest", "minimum")
    with pytest.raises(ValueError, match="unknown version_constraint 'exact'"):
        catalog.dependencies(("all",), "cached", "exact")


# --- refresh ------------------------------------------------------------------


@pytest.fixture
def refresh_files(tmp_path: Path) -> tuple[Path, Path]:
    sets = write_sets(
        tmp_path,
        """
        [sets.a]
        label = "A"
        python.dev = ["pytest", "mypy"]
        npm.dev = ["prettier"]
        """,
    )
    cache = tmp_path / "cached_versions.json"
    cache.write_text(
        json.dumps(
            {
                "python": {"pytest": "9.9.9", "ruff": "1.0.0"},
                "npm": {"prettier": "1.0.0"},
            }
        )
    )
    return sets, cache


def run_refresh(
    capsys: pytest.CaptureFixture[str], files: tuple[Path, Path], *argv: str
) -> tuple[int, list[str]]:
    sets, cache = files
    status = refresh.main(list(argv), package_sets=sets, cached_versions=cache)
    return status, capsys.readouterr().out.splitlines()


def test_refresh_rewrites_the_cache(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refresh_files: tuple[Path, Path],
) -> None:
    fake_latest(monkeypatch)
    status, out = run_refresh(capsys, refresh_files)
    assert status == 0
    assert out == [
        "+ python mypy 9.9.9",
        "- python ruff 1.0.0",
        "~ npm prettier 1.0.0 -> 8.8.8",
        "Updated cached_versions.json - review and commit the diff.",
    ]
    assert catalog.load_cached_versions(refresh_files[1]) == {
        Ecosystem.PYTHON: {"mypy": "9.9.9", "pytest": "9.9.9"},
        Ecosystem.NPM: {"prettier": "8.8.8"},
    }
    # A second run has nothing left to do.
    assert run_refresh(capsys, refresh_files) == (
        0,
        ["cached_versions.json is up to date."],
    )


def test_refresh_check_reports_without_writing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refresh_files: tuple[Path, Path],
) -> None:
    fake_latest(monkeypatch)
    before = refresh_files[1].read_text()
    status, out = run_refresh(capsys, refresh_files, "--check")
    assert status == 1
    assert out[-1] == "cached_versions.json is out of date."
    assert refresh_files[1].read_text() == before


def test_refresh_creates_a_missing_cache(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refresh_files: tuple[Path, Path],
) -> None:
    fake_latest(monkeypatch)
    refresh_files[1].unlink()
    status, out = run_refresh(capsys, refresh_files)
    assert status == 0
    assert out[0] == "+ python mypy 9.9.9"
    assert refresh_files[1].is_file()
