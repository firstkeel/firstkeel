"""Unit tests for the filters and globals the template's Jinja extension adds."""

import shlex
import string
from datetime import UTC, datetime
from itertools import pairwise
from urllib.parse import parse_qs, urlsplit

import pytest
from hypothesis import given
from hypothesis import strategies as st
from jinja2 import Environment

from firstkeel_kit import (
    copier_extension,
    dates,
    quoting,
    releases,
    slug,
    text,
    validation,
)
from firstkeel_kit.components import catalog as components
from firstkeel_kit.components import partials
from firstkeel_kit.copier_questionnaire_defaults import unset_if_none
from firstkeel_kit.github.token import url_generation
from firstkeel_kit.project_types import catalog as project_types
from firstkeel_kit.python import catalog as python_versions


def test_extension_registers_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(copier_extension, "get_default_username", lambda: "octocat")
    monkeypatch.setattr(
        copier_extension, "get_default_email", lambda: "octocat@example.com"
    )
    env = Environment(extensions=[copier_extension.CopierExtension])
    assert env.filters["slugify"] is slug.slugify
    assert env.filters["acronym"] is slug.acronym
    assert env.filters["reflow_text"] is text.reflow_text
    assert env.globals["LINE_LENGTH"] == text.LINE_LENGTH
    assert env.filters["shell_quote"] is shlex.quote
    assert env.filters["markdown_text"] is quoting.markdown_text
    assert env.filters["python_string"] is quoting.python_string
    assert env.filters["python_text"] is quoting.python_text
    assert env.filters["toml_string"] is quoting.toml_string
    default_git_user = env.globals["default_git_user"]
    assert callable(default_git_user)
    assert default_git_user() == "octocat"
    default_git_email = env.globals["default_git_email"]
    assert callable(default_git_email)
    assert default_git_email() == "octocat@example.com"
    assert env.globals["current_year"] is dates.current_year
    assert env.globals["release_workflows"] is releases.release_workflows
    assert env.globals["FIRST_RELEASE_TAG"] == releases.FIRST_RELEASE_TAG
    assert env.globals["is_owner"] is validation.is_owner
    assert env.globals["owner_or_none"] is validation.owner_or_none
    assert env.globals["OWNER_HELP"] == validation.OWNER_HELP
    assert env.globals["is_repo_name"] is validation.is_repo_name
    assert env.globals["repo_name_or_none"] is validation.repo_name_or_none
    assert env.globals["REPO_NAME_HELP"] == validation.REPO_NAME_HELP
    assert env.globals["is_package_name"] is validation.is_package_name
    assert env.globals["package_name_or_none"] is validation.package_name_or_none
    assert env.globals["PACKAGE_NAME_HELP"] == validation.PACKAGE_NAME_HELP
    assert env.globals["PACKAGE_NAME_MAX_LENGTH"] == validation.PACKAGE_NAME_MAX_LENGTH
    assert env.globals["is_project_name"] is validation.is_project_name
    assert env.globals["PROJECT_NAME_HELP"] == validation.PROJECT_NAME_HELP
    assert env.globals["is_project_description"] is validation.is_project_description
    assert (
        env.globals["PROJECT_DESCRIPTION_HELP"] == validation.PROJECT_DESCRIPTION_HELP
    )
    assert env.globals["PROJECT_NAME_MAX_LENGTH"] == validation.PROJECT_NAME_MAX_LENGTH
    assert (
        env.globals["PROJECT_DESCRIPTION_MAX_LENGTH"]
        == validation.PROJECT_DESCRIPTION_MAX_LENGTH
    )
    assert env.globals["is_email"] is validation.is_email
    assert env.globals["email_or_none"] is validation.email_or_none
    assert env.globals["EMAIL_HELP"] == validation.EMAIL_HELP
    assert env.globals["dependencies"] is project_types.project_dependencies
    assert env.globals["component_choices"] is components.component_choices
    assert env.globals["resolve_components"] is components.resolve_components
    assert env.globals["component_stack"] is components.component_stack
    assert env.globals["component"] is components.component
    assert env.globals["contributions"] is partials.contributions
    assert env.globals["project_type_choices"] is project_types.project_type_choices
    assert env.globals["project_type_spec"] is project_types.project_type_spec
    assert (
        env.globals["python_version_choices"] is python_versions.python_version_choices
    )
    assert env.globals["python_version_spec"] is python_versions.python_version_spec
    assert (
        env.globals["supported_python_lines"] is python_versions.supported_python_lines
    )
    assert env.from_string("{{ 'My Project' | slugify }}").render() == "my-project"


@pytest.mark.parametrize("helper", ["get_default_username", "get_default_email"])
def test_extension_defers_the_git_lookups(
    monkeypatch: pytest.MonkeyPatch, helper: str
) -> None:
    # They shell out to `gh` and git - building the environment must not.
    def lookup() -> str:
        raise AssertionError("looked up while building the environment")

    monkeypatch.setattr(copier_extension, helper, lookup)
    Environment(extensions=[copier_extension.CopierExtension])


def test_current_year() -> None:
    assert dates.current_year() == datetime.now(UTC).year


@pytest.mark.parametrize(
    ("value", "expected"), [(None, "UNSET"), (False, False), (0, 0), ("", "")]
)
def test_unset_if_none(value: object, expected: object) -> None:
    env = Environment()
    env.globals.update(unset_if_none=unset_if_none, UNSET="UNSET")
    assert env.compile_expression("unset_if_none(value)")(value=value) == expected


def test_slugify() -> None:
    assert slug.slugify("My Cool Project") == "my-cool-project"


@pytest.mark.parametrize(
    ("name", "expected"),
    [("my_cool-project  name", "MCPN"), ("  solo ", "S"), ("", ""), ("-_-", "")],
)
def test_acronym(name: str, expected: str) -> None:
    assert slug.acronym(name) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("my_package", True),
        ("class", False),
        ("9package", False),
        ("bad-name", False),
        ("café", False),
        (None, False),
        ("p" * validation.PACKAGE_NAME_MAX_LENGTH, True),
        ("p" * (validation.PACKAGE_NAME_MAX_LENGTH + 1), False),
    ],
)
def test_is_package_name(value: object, expected: bool) -> None:
    assert validation.is_package_name(value) is expected
    assert validation.package_name_or_none(value) == (value if expected else None)


NAME_MAX = validation.PROJECT_NAME_MAX_LENGTH


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Paradox Specifier", True),
        ("Bob's R&D (Café) v2.0 - A/B: Why?", True),
        # Decomposed é: a combining mark, as some keyboards type it.
        ("Cafe\u0301", True),
        ("Москва", True),
        ("n" * NAME_MAX, True),
        ("n" * (NAME_MAX + 1), False),
        # Escaped in the heading, so it counts one more.
        ("n" * (NAME_MAX - 6) + " www.x", False),
        # Wide characters count two columns, as rumdl measures the heading.
        ("亁" * (NAME_MAX // 2), True),
        ("亁" * (NAME_MAX // 2 + 1), False),
        ("n" * (NAME_MAX - 7) + " www.x", True),
        ('Acme "Pro"', False),
        ("Acme \\ Tool", False),
        ('end """', False),
        ("A *bold* name", False),
        ("<script>", False),
        ("a_b", False),
        ("C#", False),
        ("Acme Inc.", False),
        ("Yahoo!", False),
        ("Acme:", False),
        ("Acme,", False),
        ("", False),
        (" Acme", False),
        ("Acme ", False),
        ("Acme  Tool", False),
        ("Acme\tTool", False),
        ("Acme\nTool", False),
        ("Acme\u00a0Tool", False),
        ("Acme\u202eTool", False),
        ("Acme \U0001f680", False),
        (None, False),
    ],
)
def test_is_project_name(value: object, expected: bool) -> None:
    assert validation.is_project_name(value) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("", False),
        ("   ", False),
        ('Any "printable" \\ text: <b>, `code`, $5 & *more* \U0001f680', True),
        ("d" * validation.PROJECT_DESCRIPTION_MAX_LENGTH, True),
        ("d" * (validation.PROJECT_DESCRIPTION_MAX_LENGTH + 1), False),
        ("two\nlines", False),
        ("a\ttab", False),
        ("a\u00a0no-break space", False),
        ("zero\u200bwidth", False),
        ("bidi \u202e override", False),
        (None, False),
        (3, False),
    ],
)
def test_is_project_description(value: object, expected: bool) -> None:
    assert validation.is_project_description(value) is expected


def test_project_name_help_names_each_rule() -> None:
    # Every rule is_project_name applies is one the error spells out.
    help_text = validation.PROJECT_NAME_HELP
    for rule in (
        "letters, digits",
        "! & ' ( ) + , - . / : ?",
        "single spaces",
        "not ending in . , ; : !",
        f"at most {NAME_MAX} characters",
    ):
        assert rule in help_text


def test_project_type_descriptions_are_valid() -> None:
    # Each one is the suggested project_description, which copier validates.
    for spec in project_types.project_types().values():
        assert validation.is_project_description(spec.description)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("my-user-1", True),
        ("x", True),
        ("1password", True),
        ("PyCQA", True),
        ("a" * 39, True),
        ("a" * 40, False),
        ("abc\n", False),
        ("a-", False),
        ("-a", False),
        ("a--b", False),
        ("my_user", False),
        ("", False),
        (42, False),
    ],
)
def test_is_owner(value: object, expected: bool) -> None:
    assert validation.is_owner(value) is expected
    assert validation.owner_or_none(value) == (value if expected else None)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("my-repo-1", True),
        ("x", True),
        ("1password", True),
        ("my_repo", True),
        ("foo.js", True),
        ("a" * 100, True),
        ("a" * 101, False),
        ("abc\n", False),
        ("a-", False),
        ("a--b", False),
        (".", False),
        ("..", False),
        (".github", False),
        # GitHub allows these; Docker image and npm package names don't.
        ("MyRepo", False),
        ("_private", False),
        ("", False),
        (42, False),
    ],
)
def test_is_repo_name(value: object, expected: bool) -> None:
    assert validation.is_repo_name(value) is expected
    assert validation.repo_name_or_none(value) == (value if expected else None)


# Few characters, so separators land next to each other and at the ends often.
_NAME_TEXT = st.text(alphabet="aZ0-._\n ", max_size=8)


def _separated(value: str, chars: str, separators: str) -> bool:
    """The regex-free reading: alphanumeric runs joined by single separators."""
    return (
        value != ""
        and all(char in chars or char in separators for char in value)
        and value[0] not in separators
        and value[-1] not in separators
        and not any(a in separators and b in separators for a, b in pairwise(value))
    )


@given(_NAME_TEXT)
def test_is_owner_matches_githubs_rule(value: str) -> None:
    alphanumeric = string.ascii_letters + string.digits
    assert validation.is_owner(value) is _separated(value, alphanumeric, "-")


@given(_NAME_TEXT)
def test_is_repo_name_matches_its_rule(value: str) -> None:
    lowercase = string.ascii_lowercase + string.digits
    assert validation.is_repo_name(value) is _separated(value, lowercase, "._-")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("me@example.com", "me@example.com"),
        (
            "1234+octocat@users.noreply.github.com",
            "1234+octocat@users.noreply.github.com",
        ),
        ("me@münchen.de", "me@münchen.de"),
        ("me@localhost", None),
        ("me@@example.com", None),
        ("me @example.com", None),
        ("example.com", None),
        # Strict, not just "something@something.something".
        ("me.@example.com", None),
        ("me@exa_mple.com", None),
        ("me@example.test", None),
        # Only a bare address: the answer goes into git config as typed.
        ("Me <me@example.com>", None),
        ("<me@example.com>", None),
        (" me@example.com", None),
        ("me@example.com\n", None),
        ("", None),
        (None, None),
    ],
)
def test_email_or_none(value: object, expected: str | None) -> None:
    assert validation.is_email(value) is (expected is not None)
    assert validation.email_or_none(value) == expected


def test_pat_url_for_ai_agents() -> None:
    url = url_generation.get_pat_url_for_ai_agents("owner", "repo")
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == url_generation.BASE_URL
    query = {k: v for k, (v,) in parse_qs(parts.query).items()}
    assert query["name"] == "ai-agents_repo"
    assert query["description"].endswith("SELECT 'owner/repo'")
    assert query["target_name"] == "owner"
    assert query["expires_in"] == "30"
    assert query["contents"] == "read"
