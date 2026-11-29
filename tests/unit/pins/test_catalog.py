"""Unit tests for the pins catalog - pins.toml and what the templates render from it."""

import re
import textwrap
from collections.abc import Iterator

import pytest

from blueprint_kit.pins import catalog
from blueprint_kit.pins.catalog import Datasource, Pin, PinsError
from blueprint_kit.python.catalog import load_python_versions
from blueprint_refresh.datasources import matching
from tests.paths import PARTIALS_ROOT

DIGEST = "sha256:" + "ab" * 32
SHA = "ab" * 20
# One python image per python_version answer - read, never hard-coded, so
# moving the Python lines in versions.toml doesn't break the tests.
PYTHON_IMAGES = {v.image for v in load_python_versions().values()}
SHIPPED = catalog.load_pins()


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    caches = (catalog.pins, catalog.docker_image, catalog.github_action)
    for cached in caches:
        cached.cache_clear()
    yield
    for cached in caches:
        cached.cache_clear()


def fits(pin: Pin, version: str) -> bool:
    # The refresh's own matching, so these pin down what a refresh would pick.
    return pin.track is None or matching.fits(version, pin.track.pattern)


def parse(body: str) -> catalog.Pins:
    return catalog.parse_pins(textwrap.dedent(body))


def use_pins(monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    monkeypatch.setattr(catalog, "pins", lambda: parse(body))


# --- the shipped pins.toml ----------------------------------------------------


def test_every_shipped_pin_is_settled() -> None:
    # The tests fail until scripts/update_cached_versions has given every pin
    # a version - and a digest, where its registry has them.
    for entries in SHIPPED.values():
        for pin in entries.values():
            version, digest = catalog.settled(pin)
            assert fits(pin, version), pin.key
            assert (digest is not None) is (
                pin.datasource in {Datasource.DOCKER, Datasource.GITHUB_TAGS}
            )


def test_shipped_images_and_actions() -> None:
    assert set(SHIPPED[Datasource.DOCKER]) == {
        "uv",
        "node",
        "hadolint",
        "shellcheck",
        "betterleaks",
        "grype",
        "syft",
        "duckdb",
        *PYTHON_IMAGES,
        "postgresql",
        "mongodb",
        "qdrant",
        "neo4j",
        "redis",
        "rustfs",
        "otel-lgtm",
        "otel-collector",
    }
    assert set(SHIPPED[Datasource.GITHUB_TAGS]) == {
        "checkout",
        "setup-node",
        "setup-uv",
        "codeql",
        "attest",
        "upload-artifact",
        "download-artifact",
        "pypi-publish",
        # Not an action: the kind lab's minimum kind.
        "kind",
    }


def test_tracked_images_take_releases_only() -> None:
    images = SHIPPED[Datasource.DOCKER]
    assert fits(images["uv"], "0.13.1")
    assert not fits(images["uv"], "0.13.1-python3.14-trixie")
    assert fits(images["duckdb"], "2.0.0")
    assert not fits(images["duckdb"], "latest")
    assert fits(images["hadolint"], "v2.15.1")
    assert not fits(images["hadolint"], "v2.15.1-debian")
    assert not fits(images["hadolint"], "latest")
    assert fits(images["shellcheck"], "v0.11.0")
    assert not fits(images["shellcheck"], "stable")
    assert not fits(images["shellcheck"], "latest")
    assert fits(images["betterleaks"], "v1.10.1")
    # v2 by hand: it changes the CLI and .betterleaks.toml's format.
    assert not fits(images["betterleaks"], "v2.0.0")
    assert not fits(images["betterleaks"], "v2.0.0-rc.9")
    assert not fits(images["betterleaks"], "v1")
    assert fits(images["grype"], "v0.121.3")
    assert not fits(images["grype"], "v0.121.3-debug")
    assert not fits(images["grype"], "latest")
    assert fits(images["syft"], "v1.57.2")
    assert not fits(images["syft"], "v1.57.2-debug")
    assert not fits(images["syft"], "latest")


def test_database_images_stay_on_their_major() -> None:
    # A data volume belongs to its major: the version tag tracks the major's
    # releases, new minors included, never the next major's.
    images = SHIPPED[Datasource.DOCKER]
    assert fits(images["postgresql"], "18.6-trixie")
    assert not fits(images["postgresql"], "19.0-trixie")
    assert not fits(images["postgresql"], "18.6-alpine")
    assert fits(images["mongodb"], "9.0.2-noble")
    assert fits(images["mongodb"], "9.2.0-noble")
    assert not fits(images["mongodb"], "10.0.0-noble")
    assert not fits(images["mongodb"], "9.0.2-windowsservercore")
    assert fits(images["qdrant"], "v1.20.0")
    assert fits(images["qdrant"], "v1.21.0")
    assert not fits(images["qdrant"], "v2.0.0")
    assert not fits(images["qdrant"], "v1.20.0-unprivileged")
    assert not fits(images["qdrant"], "v1.20.0-gpu-nvidia")
    # Neo4j's year stands in for its major.
    assert fits(images["neo4j"], "2026.10.0-community-trixie")
    assert fits(images["neo4j"], "2026.11.1-community-trixie")
    assert not fits(images["neo4j"], "2027.01.0-community-trixie")
    assert not fits(images["neo4j"], "5.26.32-community-trixie")
    assert not fits(images["neo4j"], "2026.10.0-enterprise-trixie")
    assert not fits(images["neo4j"], "2026.10.0-community-ubi10")
    assert fits(images["redis"], "8.10.2-trixie")
    assert fits(images["redis"], "8.12.0-trixie")
    assert not fits(images["redis"], "9.0.0-trixie")
    assert not fits(images["redis"], "8.10.2-alpine")
    assert not fits(images["redis"], "8.10-trixie")
    # The floating tag follows the same major.
    assert images["postgresql"].floating_ref("18.6-trixie") == "18-trixie"
    assert images["neo4j"].floating_ref("2026.10.0-community-trixie") == (
        "2026-community-trixie"
    )


def test_held_images_match_the_templates() -> None:
    # The node major moves by hand, and both npm manifests' engines.node
    # (the partial they render from) follows it rather than naming its own.
    # The python lines are versions.toml's - test_python_versions.py keeps
    # those together.
    images = SHIPPED[Datasource.DOCKER]
    package_json = (PARTIALS_ROOT / "package_json.jinja").read_text()
    assert '"node": "{{ docker_image_major("node") }}.x"' in package_json
    assert images["node"].held
    assert all(images[key].held for key in PYTHON_IMAGES)


def test_shipped_actions() -> None:
    actions = SHIPPED[Datasource.GITHUB_TAGS]
    assert actions["codeql"].package == "github/codeql-action"
    assert actions["checkout"].floating == "v{major}"
    assert actions["pypi-publish"].floating_ref("v1.14.2") == "release/v1"
    assert actions["setup-uv"].floating_ref("v10.3.0") == "v10.3.0"
    assert fits(actions["checkout"], "v7.0.1")
    # Neither the floating major nor another tag family.
    assert not fits(actions["checkout"], "v7")
    assert not fits(actions["codeql"], "codeql-bundle-v2.20.0")


# --- parsing ------------------------------------------------------------------


def test_defaults() -> None:
    pins = parse(
        r"""
        [docker.tool]
        package = "ghcr.io/owner/tool"
        track = '\d+'
        floating = false

        [github-tags.action]
        package = "owner/action"
        track = false
        version = "v1.2.3"
        digest = "SHA"

        [pypi]
        ruff = { version = "1.0.0" }

        [npm."@scope/tool"]
        track = '2\..*'
        version = "2.0.0"
        """.replace("SHA", SHA)
    )
    # Every registry present, even one without pins.
    assert set(pins) == set(Datasource)
    # Added by hand, never refreshed yet: no version, no digest.
    assert pins[Datasource.DOCKER]["tool"] == Pin(
        Datasource.DOCKER,
        "tool",
        "ghcr.io/owner/tool",
        re.compile(r"\d+"),
        held=False,
        version=None,
        digest=None,
        floating=None,
    )
    action = pins[Datasource.GITHUB_TAGS]["action"]
    assert (action.track, action.held, action.floating) == (None, True, "v{major}")
    # The key is the package, unless it says otherwise.
    assert pins[Datasource.PYPI]["ruff"] == Pin(
        Datasource.PYPI, "ruff", "ruff", None, False, "1.0.0", None, None
    )
    assert pins[Datasource.NPM]["@scope/tool"].package == "@scope/tool"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("[maven]", "unknown registry 'maven'"),
        ("docker = 1", "docker must be a table"),
        ("[docker]\na = 1", r"docker\.a must be a table"),
        ("[pypi]\n'a b' = {}", r"pypi\.a b: malformed key"),
        ("[docker.a]\ntrack = false\nfloating = 'x'\nx = 1", "unknown keys"),
        ("[pypi]\na = { digest = 'x' }", "unknown keys"),
        ("[pypi]\na = { floating = 'x' }", "unknown keys"),
        ("[docker.a]\nfloating = 'x'", "needs a track: a pattern, or false"),
        ("[github-tags.a]\npackage = 'o/a'", "needs a track"),
        ("[docker.a]\ntrack = true\nfloating = 'x'", "track must be a pattern"),
        ("[docker.a]\ntrack = ''\nfloating = 'x'", "track must be a pattern"),
        ("[docker.a]\ntrack = '('\nfloating = 'x'", r"docker\.a\.track:"),
        ("[docker.a]\ntrack = '(?!x).*'\nfloating = 'x'", "RE2 lacks"),
        ("[docker.a]\ntrack = '(?<=x).*'\nfloating = 'x'", "RE2 lacks"),
        ("[docker.a]\ntrack = '(a)\\1'\nfloating = 'x'", "RE2 lacks"),
        ("[docker.a]\ntrack = false", r"docker\.a\.floating must be"),
        ("[docker.a]\ntrack = false\nfloating = 'a b'", r"floating must be"),
        ("[docker.a]\ntrack = false\nfloating = 1", r"floating must be"),
        ("[docker.a]\ntrack = false\nfloating = true", r"floating must be"),
        (
            "[docker.a]\npackage = 'Not An Image'\ntrack = false\nfloating = 'x'",
            r"docker\.a\.package must be",
        ),
        ("[github-tags.a]\ntrack = false", r"github-tags\.a\.package must be"),
        ("[pypi]\na = { version = 'a b' }", r"pypi\.a\.version must be"),
        ("[pypi]\na = { version = 1 }", r"pypi\.a\.version must be"),
        (
            "[pypi]\na = { track = '1\\..*', version = '2.0' }",
            "'2.0' doesn't match its track",
        ),
        (
            "[docker.a]\ntrack = false\nfloating = 'x'\ndigest = '" + DIGEST + "'",
            "has a digest but no version",
        ),
        (
            "[docker.a]\ntrack = false\nfloating = 'x'\nversion = '1'\ndigest = 'x'",
            r"docker\.a\.digest must be",
        ),
        (
            "[github-tags.a]\npackage = 'o/a'\ntrack = false\nversion = 'main'",
            "has no major for 'v{major}'",
        ),
    ],
)
def test_malformed_pins_are_rejected(body: str, message: str) -> None:
    with pytest.raises(PinsError, match=message):
        catalog.parse_pins(body)


@pytest.mark.parametrize(
    ("floating", "version", "expected"),
    [
        ("v{major}", "v7.0.1", "v7"),
        ("release/v{major}", "v1.14.2", "release/v1"),
        ("v{major}", "10.3.0", "v10"),
        ("{major}-trixie", "18.6-trixie", "18-trixie"),
        ("main", "anything", "main"),
        (None, "v10.3.0", "v10.3.0"),
    ],
)
def test_floating_ref(floating: str | None, version: str, expected: str) -> None:
    pin = Pin(Datasource.GITHUB_TAGS, "a", "o/a", None, True, version, SHA, floating)
    assert pin.floating_ref(version) == expected


@pytest.mark.parametrize(
    ("body", "datasource", "key"),
    [
        ("[docker.a]\ntrack = false\nfloating = 'x'", Datasource.DOCKER, "a"),
        (
            "[docker.a]\ntrack = false\nfloating = 'x'\nversion = '1'",
            Datasource.DOCKER,
            "a",
        ),
        ("[pypi]\na = {}", Datasource.PYPI, "a"),
    ],
)
def test_unsettled_pin_names_the_fix(
    body: str, datasource: Datasource, key: str
) -> None:
    pin = catalog.parse_pins(body)[datasource][key]
    with pytest.raises(PinsError, match=r"no version yet - run scripts/update_cached"):
        catalog.settled(pin)


# --- what the templates call --------------------------------------------------


@pytest.mark.parametrize("key", sorted(SHIPPED[Datasource.DOCKER]))
def test_images_render_for_each_lock(key: str) -> None:
    image = SHIPPED[Datasource.DOCKER][key]
    version = catalog.docker_image(key, "version")
    assert version == f"{image.package}:{image.version}"
    assert catalog.docker_image(key, "digest") == f"{version}@{image.digest}"
    assert catalog.docker_image(key, "latest") == (
        f"{image.package}:{image.floating_ref(version.split(':')[-1])}"
    )


def test_latest_lock_floats() -> None:
    assert catalog.docker_image("python-latest", "latest") == "python:slim"
    # An older line floats on its own tag, not on the newest line's slim.
    previous = SHIPPED[Datasource.DOCKER]["python-previous"].version
    assert catalog.docker_image("python-previous", "latest") == f"python:{previous}"
    assert catalog.docker_image("uv", "latest") == "ghcr.io/astral-sh/uv:latest"


@pytest.mark.parametrize("key", sorted(SHIPPED[Datasource.GITHUB_TAGS]))
def test_actions_render_for_each_lock(key: str) -> None:
    action = SHIPPED[Datasource.GITHUB_TAGS][key]
    name, tag = action.package, action.version
    assert tag is not None
    assert catalog.github_action(key, "sha") == f"{name}@{action.digest} # {tag}"
    assert catalog.github_action(key, "version") == f"{name}@{tag}"
    assert catalog.github_action(key, "major") == f"{name}@{action.floating_ref(tag)}"


def test_path_names_the_subdirectory() -> None:
    action = SHIPPED[Datasource.GITHUB_TAGS]["codeql"]
    assert action.version is not None
    assert catalog.github_action("codeql", "sha", "init") == (
        f"github/codeql-action/init@{action.digest} # {action.version}"
    )
    assert catalog.github_action("codeql", "major", "upload-sarif") == (
        f"github/codeql-action/upload-sarif@{action.floating_ref(action.version)}"
    )


@pytest.mark.parametrize("path", ["/init", "init/", "a//b", "in it", "x\n# y"])
def test_malformed_path_is_rejected(path: str) -> None:
    with pytest.raises(ValueError, match="malformed path"):
        catalog.github_action("codeql", "sha", path)


def test_unsettled_pin_never_renders(monkeypatch: pytest.MonkeyPatch) -> None:
    use_pins(
        monkeypatch,
        """
        [github-tags.checkout]
        package = "actions/checkout"
        track = 'v\\d+\\.\\d+\\.\\d+'
        """,
    )
    with pytest.raises(PinsError, match="checkout has no version yet"):
        catalog.github_action("checkout", "major")


def test_unknown_answers_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown docker pin 'ruby'"):
        catalog.docker_image("ruby", "version")
    with pytest.raises(ValueError, match="unknown docker_image_lock 'sha'"):
        catalog.docker_image("python-latest", "sha")
    with pytest.raises(ValueError, match="unknown github-tags pin 'nope'"):
        catalog.github_action("nope", "sha")
    with pytest.raises(ValueError, match="unknown github_action_lock 'tag'"):
        catalog.github_action("checkout", "tag")


def test_image_major_reads_the_tag() -> None:
    node = SHIPPED[Datasource.DOCKER]["node"].version
    assert node is not None
    assert catalog.docker_image_major("node") == node.split("-")[0]


def test_image_major_needs_a_number(monkeypatch: pytest.MonkeyPatch) -> None:
    use_pins(
        monkeypatch,
        f"""
        [docker.a]
        track = false
        floating = "x"
        version = "slim"
        digest = "sha256:{"0" * 64}"
        """,
    )
    with pytest.raises(PinsError, match="tag 'slim' has no major"):
        catalog.docker_image_major("a")


def test_image_name_drops_the_tag() -> None:
    assert catalog.docker_image_name("postgresql") == "postgres"
    assert catalog.docker_image_name("uv") == "ghcr.io/astral-sh/uv"
    with pytest.raises(ValueError, match="unknown docker pin 'ruby'"):
        catalog.docker_image_name("ruby")


def test_python_package_version_reads_the_pin() -> None:
    pins = catalog.load_pins()[Datasource.PYPI]
    assert catalog.python_package_version("marimo") == pins["marimo"].version
    with pytest.raises(ValueError, match="unknown pypi pin 'nope'"):
        catalog.python_package_version("nope")


def test_github_release_version_drops_the_v() -> None:
    pins = catalog.load_pins()[Datasource.GITHUB_TAGS]
    tag = pins["kind"].version
    assert tag is not None
    assert tag.startswith("v")
    assert catalog.github_release_version("kind") == tag[1:]
    with pytest.raises(ValueError, match="unknown github-tags pin 'nope'"):
        catalog.github_release_version("nope")
