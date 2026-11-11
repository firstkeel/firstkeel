"""Unit tests for the filters and globals the template's Jinja extension adds."""

import shlex
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from jinja2 import Environment

from blueprint_kit import copier_extension, dates, slug, text, validation
from blueprint_kit.components import catalog as components
from blueprint_kit.components import partials
from blueprint_kit.copier_questionnaire_defaults import unset_if_none
from blueprint_kit.github.token import url_generation
from blueprint_kit.project_types import catalog as project_types
from blueprint_kit.python import catalog as python_versions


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
    default_git_user = env.globals["default_git_user"]
    assert callable(default_git_user)
    assert default_git_user() == "octocat"
    default_git_email = env.globals["default_git_email"]
    assert callable(default_git_email)
    assert default_git_email() == "octocat@example.com"
    assert env.globals["current_year"] is dates.current_year
    assert env.globals["is_slug"] is validation.is_slug
    assert env.globals["SLUG_HELP"] == validation.SLUG_HELP
    assert env.globals["is_package_name"] is validation.is_package_name
    assert env.globals["package_name_or_none"] is validation.package_name_or_none
    assert env.globals["PACKAGE_NAME_HELP"] == validation.PACKAGE_NAME_HELP
    assert env.globals["PACKAGE_NAME_MAX_LENGTH"] == validation.PACKAGE_NAME_MAX_LENGTH
    assert env.globals["is_short_text"] is validation.is_short_text
    assert env.globals["text_help"] is validation.text_help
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


@pytest.mark.parametrize(
    ("value", "expected"),
    [("", True), ("a b", True), ("abcd", False), (None, False), (3, False)],
)
def test_is_short_text(value: object, expected: bool) -> None:
    assert validation.is_short_text(value, 3) is expected


def test_text_help_names_the_limit() -> None:
    assert "at most 7 characters" in validation.text_help(7)


def test_project_type_descriptions_fit_their_limit() -> None:
    # Each one is the suggested project_description, which copier validates.
    for spec in project_types.project_types().values():
        assert validation.is_short_text(
            spec.description, validation.PROJECT_DESCRIPTION_MAX_LENGTH
        )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("my-project2", "my-project2"),
        ("a", None),
        ("My-Project", None),
        ("2project", None),
        (42, None),
    ],
)
def test_slug_or_none(value: object, expected: str | None) -> None:
    assert validation.is_slug(value) is (expected is not None)
    assert validation.slug_or_none(value) == expected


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
