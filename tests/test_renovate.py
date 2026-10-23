"""
Keeps renovate.json and pins.toml in step - offline, without Renovate.

Renovate moves the template's pins with regex custom managers that read
pins.toml's layout. These tests run the very same matchStrings the way
Renovate applies them, so a pin Renovate would no longer see - or would read
differently from future_package/pins/catalog.py - fails here, not silently
in production.
"""

import json
import re
import textwrap
from pathlib import Path
from typing import Any

import pytest
from future_package.pins.catalog import PINS_FILE, Datasource, Pins, parse_pins

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "renovate.json").read_text())
MANAGERS = CONFIG["customManagers"]


def python_regex(renovate: str) -> re.Pattern[str]:
    """Spell a Renovate (RE2 / JavaScript) regex the way Python's re does."""
    return re.compile(renovate.replace("(?<", "(?P<"))


def extract(text: str) -> dict[Datasource, dict[str, dict[str, Any]]]:
    """
    Extract the pins from a pins.toml text, as Renovate's managers would.

    Returns:
        dict[Datasource, dict[str, dict[str, Any]]]: Each manager's
            datasource, then each dependency's depName, mapped to its
            captured groups.
    """
    found: dict[Datasource, dict[str, dict[str, Any]]] = {}
    for manager in MANAGERS:
        regexes = [python_regex(s) for s in manager["matchStrings"]]
        texts = [text]
        if manager.get("matchStringsStrategy") == "recursive":
            # Each regex runs on what the one before it matched.
            for regex in regexes[:-1]:
                texts = [m[0] for t in texts for m in regex.finditer(t)]
        deps = found.setdefault(Datasource(manager["datasourceTemplate"]), {})
        for part in texts:
            for match in regexes[-1].finditer(part):
                groups = match.groupdict()
                assert groups["depName"] not in deps, groups["depName"]
                deps[groups["depName"]] = groups
    return found


def expected(pins: Pins) -> dict[Datasource, dict[str, dict[str, Any]]]:
    """Spell every settled pin as the groups Renovate should capture for it."""
    return {
        datasource: {
            key: {
                "depName": key,
                "packageName": pin.package,
                "currentValue": pin.version,
                "currentDigest": pin.digest,
                "extractVersion": pin.track.pattern if pin.track else None,
                "depType": "false" if pin.held else None,
            }
            for key, pin in entries.items()
            if pin.version is not None
        }
        for datasource, entries in pins.items()
    }


def normalized(found: dict[Datasource, dict[str, dict[str, Any]]]) -> object:
    # Renovate looks a dependency up by its depName when no packageName is
    # captured - and so does the catalog, which defaults package to the key.
    # A group a regex doesn't have is one it never captures: [pypi] and
    # [npm] pins have no digest.
    return {
        datasource: {
            key: {
                "currentDigest": None,
                **groups,
                "packageName": groups["packageName"] or key,
            }
            for key, groups in deps.items()
        }
        for datasource, deps in found.items()
    }


def test_there_is_a_manager_per_registry() -> None:
    assert [Datasource(m["datasourceTemplate"]) for m in MANAGERS] == list(Datasource)
    assert CONFIG["enabledManagers"] == ["custom.regex"]
    pins = str(PINS_FILE.relative_to(ROOT))
    for manager in MANAGERS:
        (pattern,) = manager["managerFilePatterns"]
        assert re.fullmatch(pattern.strip("/"), pins), pattern


def test_renovate_sees_every_shipped_pin_as_the_catalog_does() -> None:
    text = PINS_FILE.read_text()
    assert normalized(extract(text)) == expected(parse_pins(text))


SAMPLE = r"""
    [docker.bare]
    track = '\d+'
    floating = "latest"
    version = "1"
    digest = "sha256:DIGEST"

    # A pin can carry comments between its fields, in either quotes.
    [docker.commented]
    package = "ghcr.io/owner/image"  # where it lives
    # releases only
    track = false
    # none
    floating = false
    version = '1-slim'  # held
    digest = 'sha256:DIGEST'

    # Added by hand, not refreshed yet: nothing for Renovate to move.
    [docker.draft]
    track = '\d+'
    floating = "latest"

    [github-tags.action]
    package = "owner/action"
    track = 'v\d+\.\d+\.\d+'
    version = "v1.2.3"
    digest = "SHA"

    [pypi]
    plain = { version = "1.0.0" }
    old-line = { package = "plain", track = '1\..*', version = "1.0.0" }  # note
    held = { track = false, version = '2.0' }
    draft = {}

    [npm]
    "@scope/tool" = { version = "3.0.0" }
    """.replace("DIGEST", "ab" * 32).replace("SHA", "cd" * 20)


def test_renovate_reads_every_layout_pins_toml_allows() -> None:
    text = textwrap.dedent(SAMPLE)
    found = extract(text)
    assert normalized(found) == expected(parse_pins(text))
    # Drafts are the refresh's to fill in.
    assert "draft" not in found[Datasource.DOCKER]
    assert "draft" not in found[Datasource.PYPI]


@pytest.mark.parametrize(
    ("field", "expected_template"),
    [
        (
            "extractVersionTemplate",
            "{{#if extractVersion}}^(?<version>{{{extractVersion}}})${{/if}}",
        ),
        ("depTypeTemplate", "{{#if depType}}held{{else}}tracked{{/if}}"),
    ],
)
def test_templates_turn_track_into_renovate_terms(
    field: str, expected_template: str
) -> None:
    # A track must match a whole version, as catalog.py's fullmatch does; a
    # held pin's updates are switched off by the packageRule below.
    assert {manager[field] for manager in MANAGERS} == {expected_template}


def test_held_pins_only_move_their_digest() -> None:
    (rule,) = [r for r in CONFIG["packageRules"] if "matchDepTypes" in r]
    assert rule["matchDepTypes"] == ["held"]
    assert rule["matchUpdateTypes"] == ["major", "minor", "patch"]
    assert rule["enabled"] is False
