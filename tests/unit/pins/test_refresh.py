"""Unit tests for the pins refresh - lookups, report and in-place rewrite, network faked."""

import textwrap
from dataclasses import replace
from pathlib import Path

import pytest
from future_package.pins import refresh
from future_package.pins.catalog import Datasource, PinsError, parse_pins
from future_package.pins.datasources import docker, github_tags, packages

DIGEST = "sha256:" + "ab" * 32
NEW_DIGEST = "sha256:" + "cd" * 32
SHA = "ab" * 20
NEW_SHA = "cd" * 20


def fake_registries(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Stand in for every datasource's lookups; return what was asked."""
    asked: list[tuple[str, ...]] = []

    def answer(name: str, result: str | None) -> object:
        def lookup(*args: str) -> str | None:
            asked.append((name, *args))
            return result

        return lookup

    for module, name, result in [
        (packages, "get_latest_pypi_version", "9.9.9"),
        (packages, "get_matching_pypi_version", "1.9.9"),
        (packages, "get_latest_npm_version", "8.8.8"),
        (packages, "get_matching_npm_version", "2.8.8"),
        (docker, "get_latest_tag", "9.9.9"),
        (docker, "get_latest_digest", NEW_DIGEST),
        (github_tags, "get_latest_tag", "v9.9.9"),
        (github_tags, "get_commit", NEW_SHA),
        (github_tags, "require_ref", None),
    ]:
        monkeypatch.setattr(module, name, answer(f"{module.__name__}.{name}", result))
    return asked


def write(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(textwrap.dedent(body).lstrip())
    return path


SETS = """
    [sets.a]
    label = "A"
    python.dev = ["mypy", "pydantic-v1", "pytest"]
    npm.dev = ["@scope/tool", "prettier"]
    """

PINS = r"""
    # Images.
    [docker.tool]
    package = "ghcr.io/owner/tool"
    track = '\d+\.\d+\.\d+'
    floating = "{major}"
    version = "1.0.0"  # keeps its comment
    digest = "DIGEST"

    [docker.base]
    track = false
    floating = "slim"
    version = '1-slim'
    digest = 'DIGEST'

    # Added by hand: no version, no digest yet.
    [docker.fresh]
    track = '\d+\.\d+\.\d+'
    floating = false

    [github-tags.action]
    package = "owner/action"
    track = 'v\d+\.\d+\.\d+'
    version = "v1.0.0"
    digest = "SHA"

    # Kept in step with package_sets.toml.
    [pypi]
    gone = { version = "1.0.0" }
    pydantic-v1 = { package = "pydantic", track = '1\..*', version = "1.0.0" }  # old
    pytest = { version = "9.9.9" }

    [npm]
    "@scope/tool" = { track = '2\..*', version = '2.0.0' }
    prettier = {}
    """.replace("DIGEST", DIGEST).replace("SHA", SHA)

REFRESHED = r"""
    # Images.
    [docker.tool]
    package = "ghcr.io/owner/tool"
    track = '\d+\.\d+\.\d+'
    floating = "{major}"
    version = "9.9.9"  # keeps its comment
    digest = "NEW_DIGEST"

    [docker.base]
    track = false
    floating = "slim"
    version = '1-slim'
    digest = 'NEW_DIGEST'

    # Added by hand: no version, no digest yet.
    [docker.fresh]
    track = '\d+\.\d+\.\d+'
    floating = false
    version = "9.9.9"
    digest = "NEW_DIGEST"

    [github-tags.action]
    package = "owner/action"
    track = 'v\d+\.\d+\.\d+'
    version = "v9.9.9"
    digest = "NEW_SHA"

    # Kept in step with package_sets.toml.
    [pypi]
    mypy = { version = "9.9.9" }
    pydantic-v1 = { package = "pydantic", track = '1\..*', version = "1.9.9" }  # old
    pytest = { version = "9.9.9" }

    [npm]
    "@scope/tool" = { track = '2\..*', version = '2.8.8' }
    prettier = { version = "8.8.8" }
    """.replace("NEW_DIGEST", NEW_DIGEST).replace("NEW_SHA", NEW_SHA)


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    return write(tmp_path, "pins.toml", PINS), write(tmp_path, "sets.toml", SETS)


def run(
    capsys: pytest.CaptureFixture[str], files: tuple[Path, Path], *argv: str
) -> tuple[int, list[str]]:
    pins_file, sets = files
    status = refresh.main(list(argv), pins_file=pins_file, package_sets=sets)
    return status, capsys.readouterr().out.splitlines()


# --- main ---------------------------------------------------------------------


def test_refresh_edits_pins_toml_in_place(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files: tuple[Path, Path],
) -> None:
    asked = fake_registries(monkeypatch)
    status, out = run(capsys, files)
    assert status == 0
    tool = "ghcr.io/owner/tool"
    assert out == [
        f"~ docker base base:1-slim@{DIGEST} -> base:1-slim@{NEW_DIGEST}",
        f"+ docker fresh fresh:9.9.9@{NEW_DIGEST}",
        f"~ docker tool {tool}:1.0.0@{DIGEST} -> {tool}:9.9.9@{NEW_DIGEST}",
        (
            f"~ github-tags action owner/action@{SHA} (v1.0.0)"
            f" -> owner/action@{NEW_SHA} (v9.9.9)"
        ),
        "- pypi gone gone==1.0.0",
        "+ pypi mypy mypy==9.9.9",
        "~ pypi pydantic-v1 pydantic==1.0.0 -> pydantic==1.9.9",
        "~ npm @scope/tool @scope/tool@2.0.0 -> @scope/tool@2.8.8",
        "+ npm prettier prettier@8.8.8",
        "Updated pins.toml - review and commit the diff.",
    ]
    # Comments, order and layout stay; only versions and digests move.
    assert files[0].read_text() == textwrap.dedent(REFRESHED).lstrip()
    # A held pin's version stays put; only its digest is looked up.
    assert ("future_package.pins.datasources.docker.get_latest_tag", "base") not in {
        call[:2] for call in asked
    }
    # Every floating ref is checked - but a pin without one has none to check.
    refs = {call[1:] for call in asked if call[0].endswith("require_ref")} | {
        call[1:]
        for call in asked
        if call[0].endswith("docker.get_latest_digest") and call[2] != "9.9.9"
    }
    assert refs == {
        ("owner/action", "v9"),
        (tool, "9"),
        ("base", "slim"),
        ("base", "1-slim"),
    }
    # A second run has nothing left to do.
    assert run(capsys, files) == (0, ["pins.toml is up to date."])


def test_check_reports_without_writing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files: tuple[Path, Path],
) -> None:
    fake_registries(monkeypatch)
    before = files[0].read_text()
    status, out = run(capsys, files, "--check")
    assert status == 1
    assert out[-1] == "pins.toml is out of date."
    assert files[0].read_text() == before


def test_missing_registry_table_is_added(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    fake_registries(monkeypatch)
    files = (
        write(tmp_path, "pins.toml", "[pypi]\nruff = { version = '9.9.9' }\n"),
        write(tmp_path, "sets.toml", '[sets.a]\nlabel = "A"\nnpm.dev = ["prettier"]\n'),
    )
    assert run(capsys, files)[0] == 0
    # ruff goes - no set names it - and [npm] comes, for prettier.
    assert files[0].read_text() == (
        '[pypi]\n\n[npm]\nprettier = { version = "8.8.8" }\n'
    )


# --- what the refresh refuses -------------------------------------------------


def test_held_pin_needs_a_version(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    fake_registries(monkeypatch)
    files = (
        write(tmp_path, "pins.toml", "[docker.a]\ntrack = false\nfloating = 'x'\n"),
        write(tmp_path, "sets.toml", SETS),
    )
    with pytest.raises(PinsError, match=r"docker\.a: `track = false` holds"):
        run(capsys, files)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        # A table orphan isn't one line to drop.
        (
            "[pypi]\nruff = { version = '1' }\n\n[pypi.gone]\nversion = '1.0.0'\n",
            r"no package set names pypi\.gone any more - remove it",
        ),
        # Dotted keys: no table to find the pin in.
        (
            (
                "docker.a.track = false\ndocker.a.floating = 'x'\n"
                f"docker.a.version = '1'\ndocker.a.digest = '{DIGEST}'\n"
            ),
            r"can't find docker\.a to update it",
        ),
        # A triple-quoted digest isn't edited: a second one would be added,
        # and the file would no longer parse - so nothing is written.
        (
            (
                "[docker.a]\ntrack = false\nfloating = 'x'\n"
                f'version = "1"\ndigest = """{DIGEST}"""\n'
            ),
            "couldn't edit pins.toml safely",
        ),
    ],
)
def test_layout_it_cannot_edit_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    body: str,
    message: str,
) -> None:
    fake_registries(monkeypatch)
    files = (
        write(tmp_path, "pins.toml", body),
        write(tmp_path, "sets.toml", '[sets.a]\nlabel = "A"\n'),
    )
    with pytest.raises(PinsError, match=message):
        run(capsys, files)
    assert files[0].read_text() == body


# --- pieces -------------------------------------------------------------------


def test_inline_pins_under_any_table_are_edited() -> None:
    text = (
        "[docker]\n"
        f'a = {{ track = false, floating = "x", version = "1", digest = "{DIGEST}" }}\n'
    )
    old = parse_pins(text)
    pin = old[Datasource.DOCKER]["a"]
    new = {**old, Datasource.DOCKER: {"a": replace(pin, digest=NEW_DIGEST)}}
    edited = refresh.rewrite(text, old, new)
    assert edited == (
        "[docker]\n"
        f'a = {{ track = false, floating = "x", version = "1", '
        f'digest = "{NEW_DIGEST}" }}\n'
    )


def test_latest_pins_of_nothing_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = fake_registries(monkeypatch)
    assert refresh.latest_pins({d: {} for d in Datasource}) == {
        d: {} for d in Datasource
    }
    assert asked == []
