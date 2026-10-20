"""Unit tests for the GitHub Actions catalog, its references and refresh, network faked."""

import json
import re
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest
from future_package.github.actions import catalog, refresh
from future_package.github.actions.catalog import Action, ActionCatalogError, Pin

SHA = "ab" * 20
NEW_SHA = "cd" * 20
RELEASE = r"v\d+\.\d+\.\d+"


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (catalog.actions, catalog.github_action)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def fake_github(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Stand in for the GitHub lookups; return what was asked."""
    asked: list[tuple[str, ...]] = []

    def get_latest_tag(repository: str, pattern: str) -> str:
        asked.append(("tag", repository, pattern))
        return "v9.9.9"

    def get_commit(repository: str, tag: str) -> str:
        asked.append(("commit", repository, tag))
        return NEW_SHA

    def require_ref(repository: str, ref: str) -> None:
        asked.append(("ref", repository, ref))

    monkeypatch.setattr(catalog, "get_latest_tag", get_latest_tag)
    monkeypatch.setattr(catalog, "get_commit", get_commit)
    monkeypatch.setattr(catalog, "require_ref", require_ref)
    return asked


def write_actions(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "actions.toml"
    path.write_text(textwrap.dedent(body))
    return path


# --- actions.toml -------------------------------------------------------------


def test_actions_toml_loads() -> None:
    actions = catalog.load_actions()
    assert set(actions) == {
        "checkout",
        "setup-python",
        "setup-node",
        "setup-uv",
        "codeql",
        "pypi-publish",
    }
    assert actions["codeql"].repository == "github/codeql-action"
    assert actions["checkout"].floating == "v{major}"
    assert actions["pypi-publish"].floating_ref("v1.14.2") == "release/v1"
    assert actions["setup-uv"].floating_ref("v10.3.0") == "v10.3.0"
    assert actions["checkout"].fits("v7.0.1")
    # Neither the floating major nor another tag family.
    assert not actions["checkout"].fits("v7")
    assert not actions["codeql"].fits("codeql-bundle-v2.20.0")


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("[other]", "unknown top-level keys"),
        ("[actions.a]\nrepository = 'o/a'", "exactly one of tag and track"),
        (
            "[actions.a]\nrepository = 'o/a'\ntag = 'v1'\ntrack = 'v1'",
            "exactly one of tag and track",
        ),
        ("[actions.a]\ntag = 'v1'", r"actions\.a\.repository must be"),
        ("[actions.a]\nrepository = 'o/a'\ntrack = '('", r"actions\.a\.track"),
        ("[actions.a]\nrepository = 'o/a'\ntag = 'v1'\npath = 'x'", "unknown keys"),
        ("actions = 1", "actions must be a table"),
        (
            "[actions.a]\nrepository = 'o/a'\ntag = 'v1'\nfloating = 'a b'",
            r"actions\.a\.floating must be",
        ),
        (
            "[actions.a]\nrepository = 'o/a'\ntag = 'v1'\nfloating = 1",
            r"actions\.a\.floating must be",
        ),
        (
            "[actions.a]\nrepository = 'o/a'\ntag = 'v1'\nfloating = true",
            r"actions\.a\.floating must be",
        ),
    ],
)
def test_malformed_actions_are_rejected(
    tmp_path: Path, body: str, message: str
) -> None:
    with pytest.raises(ActionCatalogError, match=message):
        catalog.load_actions(write_actions(tmp_path, body))


# --- cached_actions.json ------------------------------------------------------


def test_every_action_has_a_fitting_cached_pin() -> None:
    # The tests fail until scripts/update_cached_versions has run for every
    # action in actions.toml - and the cache holds nothing else.
    actions, pins = catalog.load_actions(), catalog.load_cached_actions()
    assert catalog.stale_pins(actions, pins) == []
    assert set(pins) == set(actions)


def test_cached_actions_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "cached_actions.json"
    pins = {"b": Pin("o/b", "v2.0.0", SHA), "a": Pin("o/a", "v1.0.0", NEW_SHA)}
    catalog.dump_cached_actions(pins, path)
    assert catalog.load_cached_actions(path) == pins
    assert list(json.loads(path.read_text())) == ["a", "b"]
    assert path.read_text().endswith("}\n")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "must be a table"),
        ({"a": "v1"}, r"a must be a table"),
        ({"a": {"repository": "o/a", "tag": "v1"}}, "must hold exactly"),
        (
            {"a": {"repository": "o/a", "tag": "v1", "sha": SHA, "x": 1}},
            "must hold exactly",
        ),
        ({"a": {"repository": "o/a", "tag": 1, "sha": SHA}}, r"a\.tag must be"),
        ({"a": {"repository": "o/a", "tag": "v1", "sha": "abc"}}, "sha must be"),
        ({"a": {"repository": "o/a", "tag": "v1", "sha": "AB" * 20}}, "sha must be"),
    ],
)
def test_malformed_cached_actions_are_rejected(
    tmp_path: Path, data: object, message: str
) -> None:
    path = tmp_path / "cached_actions.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ActionCatalogError, match=message):
        catalog.load_cached_actions(path)


# --- references ---------------------------------------------------------------


@pytest.mark.parametrize("key", sorted(catalog.load_actions()))
def test_cached_source_renders_the_cache_for_each_lock(
    monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    asked = fake_github(monkeypatch)
    action, pin = catalog.load_actions()[key], catalog.load_cached_actions()[key]
    name = pin.repository
    assert catalog.github_action(key, "cached", "sha") == (
        f"{name}@{pin.sha} # {pin.tag}"
    )
    assert catalog.github_action(key, "cached", "version") == f"{name}@{pin.tag}"
    assert catalog.github_action(key, "cached", "major") == (
        f"{name}@{action.floating_ref(pin.tag)}"
    )
    assert asked == []


def test_path_names_the_subdirectory(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_github(monkeypatch)
    pin = catalog.load_cached_actions()["codeql"]
    assert catalog.github_action("codeql", "cached", "sha", "init") == (
        f"github/codeql-action/init@{pin.sha} # {pin.tag}"
    )
    assert catalog.github_action("codeql", "latest", "major", "upload-sarif") == (
        "github/codeql-action/upload-sarif@v9"
    )


@pytest.mark.parametrize("path", ["/init", "init/", "a//b", "in it", "x\n# y"])
def test_malformed_path_is_rejected(path: str) -> None:
    with pytest.raises(ValueError, match="malformed path"):
        catalog.github_action("codeql", "cached", "sha", path)


@pytest.mark.parametrize(
    ("lock", "expected", "lookups"),
    [
        ("sha", f"actions/checkout@{NEW_SHA} # v9.9.9", [("commit", "v9.9.9")]),
        ("version", "actions/checkout@v9.9.9", []),
        ("major", "actions/checkout@v9", [("ref", "v9")]),
    ],
)
def test_latest_source_looks_up_only_what_the_lock_needs(
    monkeypatch: pytest.MonkeyPatch,
    lock: str,
    expected: str,
    lookups: list[tuple[str, str]],
) -> None:
    asked = fake_github(monkeypatch)
    assert catalog.github_action("checkout", "latest", lock) == expected
    assert asked == [
        ("tag", "actions/checkout", RELEASE),
        *((kind, "actions/checkout", ref) for kind, ref in lookups),
    ]


def test_latest_pins_check_the_floating_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = fake_github(monkeypatch)
    action = Action("o/a", "v1.2.3", "release/v{major}")
    assert catalog.latest_pins({"a": action}) == {"a": Pin("o/a", "v1.2.3", NEW_SHA)}
    # A fixed tag needs no tag lookup.
    assert asked == [("ref", "o/a", "release/v1"), ("commit", "o/a", "v1.2.3")]


@pytest.mark.parametrize(
    ("floating", "tag", "expected"),
    [
        ("v{major}", "v7.0.1", "v7"),
        ("release/v{major}", "v1.14.2", "release/v1"),
        ("v{major}", "10.3.0", "v10"),
        ("main", "anything", "main"),
        (None, "v10.3.0", "v10.3.0"),
    ],
)
def test_floating_ref(floating: str | None, tag: str, expected: str) -> None:
    assert Action("o/a", tag, floating).floating_ref(tag) == expected


def test_floating_false_loads_as_none(tmp_path: Path) -> None:
    path = write_actions(
        tmp_path, "[actions.a]\nrepository = 'o/a'\ntag = 'v1'\nfloating = false"
    )
    assert catalog.load_actions(path)["a"].floating is None


def test_floating_ref_needs_a_major() -> None:
    with pytest.raises(ActionCatalogError, match="has no major"):
        Action("o/a", "main").floating_ref("main")


@pytest.mark.parametrize(
    "pins",
    [
        {},
        # Another repository than actions.toml names.
        {"checkout": Pin("someone/checkout", "v7.0.1", SHA)},
        # A tag the track doesn't match.
        {"checkout": Pin("actions/checkout", "v7", SHA)},
    ],
)
def test_stale_cached_pin_names_the_fix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pins: dict[str, Pin]
) -> None:
    path = tmp_path / "cached_actions.json"
    catalog.dump_cached_actions(pins, path)
    load = catalog.load_cached_actions
    monkeypatch.setattr(catalog, "load_cached_actions", lambda: load(path))
    with pytest.raises(
        ActionCatalogError, match=r"checkout action.*run scripts/update_cached_versions"
    ):
        catalog.github_action("checkout", "cached", "sha")


def test_stale_fixed_tag_is_caught() -> None:
    action = Action("o/a", "v1.2.3")
    assert catalog.stale_pins({"a": action}, {"a": Pin("o/a", "v1.2.4", SHA)}) == ["a"]
    assert catalog.stale_pins({"a": action}, {"a": Pin("o/a", "v1.2.3", SHA)}) == []


def test_unknown_answers_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown action 'nope'"):
        catalog.github_action("nope", "cached", "sha")
    with pytest.raises(ValueError, match="unknown version_source 'newest'"):
        catalog.github_action("checkout", "newest", "sha")
    with pytest.raises(ValueError, match="unknown github_action_lock 'tag'"):
        catalog.github_action("checkout", "cached", "tag")


def test_latest_pins_of_nothing_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = fake_github(monkeypatch)
    assert catalog.latest_pins({}) == {}
    assert asked == []


def test_latest_tag_uses_the_track(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = fake_github(monkeypatch)
    assert catalog.latest_tag(Action("o/a", re.compile(RELEASE))) == "v9.9.9"
    assert asked == [("tag", "o/a", RELEASE)]


# --- refresh ------------------------------------------------------------------


@pytest.fixture
def refresh_files(tmp_path: Path) -> tuple[Path, Path]:
    actions = write_actions(
        tmp_path,
        r"""
        [actions.tool]
        repository = "owner/tool"
        track = 'v\d+\.\d+\.\d+'

        [actions.base]
        repository = "owner/base"
        tag = "v1.0.0"
        """,
    )
    cache = tmp_path / "cached_actions.json"
    catalog.dump_cached_actions(
        {
            "base": Pin("owner/base", "v1.0.0", SHA),
            "gone": Pin("owner/gone", "v1.0.0", SHA),
        },
        cache,
    )
    return actions, cache


def run_refresh(
    capsys: pytest.CaptureFixture[str], files: tuple[Path, Path], *argv: str
) -> tuple[int, list[str]]:
    actions, cache = files
    status = refresh.main(list(argv), actions=actions, cached_actions=cache)
    return status, capsys.readouterr().out.splitlines()


def test_refresh_rewrites_the_cache(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refresh_files: tuple[Path, Path],
) -> None:
    asked = fake_github(monkeypatch)
    status, out = run_refresh(capsys, refresh_files)
    assert status == 0
    assert {(repo, ref) for kind, repo, ref in asked if kind == "ref"} == {
        ("owner/base", "v1"),
        ("owner/tool", "v9"),
    }
    assert out == [
        f"~ base owner/base@{SHA} (v1.0.0) -> owner/base@{NEW_SHA} (v1.0.0)",
        f"- gone owner/gone@{SHA} (v1.0.0)",
        f"+ tool owner/tool@{NEW_SHA} (v9.9.9)",
        "Updated cached_actions.json - review and commit the diff.",
    ]
    assert catalog.load_cached_actions(refresh_files[1]) == {
        "base": Pin("owner/base", "v1.0.0", NEW_SHA),
        "tool": Pin("owner/tool", "v9.9.9", NEW_SHA),
    }
    # A second run has nothing left to do.
    assert run_refresh(capsys, refresh_files) == (
        0,
        ["cached_actions.json is up to date."],
    )


def test_refresh_check_reports_without_writing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refresh_files: tuple[Path, Path],
) -> None:
    fake_github(monkeypatch)
    before = refresh_files[1].read_text()
    status, out = run_refresh(capsys, refresh_files, "--check")
    assert status == 1
    assert out[-1] == "cached_actions.json is out of date."
    assert refresh_files[1].read_text() == before


def test_refresh_creates_a_missing_cache(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refresh_files: tuple[Path, Path],
) -> None:
    fake_github(monkeypatch)
    refresh_files[1].unlink()
    status, _ = run_refresh(capsys, refresh_files)
    assert status == 0
    assert set(catalog.load_cached_actions(refresh_files[1])) == {"base", "tool"}
