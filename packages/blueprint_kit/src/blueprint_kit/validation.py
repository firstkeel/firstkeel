import keyword
import re
from enum import StrEnum

from email_validator import EmailNotValidError, validate_email

from blueprint_kit.text import LINE_LENGTH

PACKAGE_NAME_MAX_LENGTH = 40

PACKAGE_NAME_HELP = (
    "must be a valid ASCII Python identifier, not a keyword, and at most "
    f"{PACKAGE_NAME_MAX_LENGTH} characters - longer names push the generated "
    f"imports past ruff's {LINE_LENGTH}-column line length. It doesn't have to "
    "match "
    "repo_name: pick a shorter import name."
)


def is_package_name(value: object) -> bool:
    """Accept a single ASCII Python import name, excluding reserved keywords."""
    return (
        isinstance(value, str)
        and value.isascii()
        and value.isidentifier()
        and not keyword.iskeyword(value)
        and len(value) <= PACKAGE_NAME_MAX_LENGTH
    )


def package_name_or_none(value: object) -> str | None:
    """
    Pass a value through only if it is a valid package name.

    The package_name counterpart of `repo_name_or_none`: a repo_name longer than the
    package name limit, or one that is a keyword, would otherwise suggest a
    default the question's own validator rejects - and abort the run.

    Returns:
        str | None: The value if it is a valid package name, otherwise None.
    """
    return str(value) if is_package_name(value) else None


# Free text, so rumdl can't let it overflow the way it lets a word without
# spaces, and reflow_text can't wrap a heading: the name heads
# `# <name> documentation`.
PROJECT_NAME_MAX_LENGTH = LINE_LENGTH - len("#  documentation")
PROJECT_DESCRIPTION_MAX_LENGTH = 350

PROJECT_DESCRIPTION_HELP = (
    f"must be at most {PROJECT_DESCRIPTION_MAX_LENGTH} characters - GitHub's "
    "limit for a repository description, which scripts/setup_git sets."
)


def text_help(max_length: int) -> str:
    """The error for a free-text answer over its limit - naming the limit's reason."""
    return (
        f"must be at most {max_length} characters - longer text pushes the "
        f"generated Markdown past rumdl's {LINE_LENGTH}-column line length."
    )


def is_short_text(value: object, max_length: int) -> bool:
    """Never raises, whatever it is handed."""
    return isinstance(value, str) and len(value) <= max_length


# GitHub's rule for user and organization names.
OWNER_MAX_LENGTH = 39
_OWNER = re.compile(r"[A-Za-z0-9](?:-?[A-Za-z0-9])*")

OWNER_HELP = (
    "must be a GitHub user or organization name: letters, digits and single "
    "hyphens, not starting or ending with a hyphen, at most "
    f"{OWNER_MAX_LENGTH} characters."
)

# Narrower than GitHub's rule ([A-Za-z0-9._-], not `.` or `..`): the name is
# also the Docker image name, which must be lowercase with separators only
# between alphanumerics, and part of the npm package name, which must be
# lowercase and can't start with `.` or `_`.
REPO_NAME_MAX_LENGTH = 100
_REPO_NAME = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")

REPO_NAME_HELP = (
    "must be lowercase letters and digits, joined by single `.`, `_` or `-`, "
    f"at most {REPO_NAME_MAX_LENGTH} characters - it is also the Docker image "
    "and npm package name, which must be lowercase."
)


def _full_match(pattern: re.Pattern[str], value: object, max_length: int) -> bool:
    # fullmatch, not search with `$`: `$` also matches before a trailing newline.
    return (
        isinstance(value, str)
        and len(value) <= max_length
        and pattern.fullmatch(value) is not None
    )


def is_owner(value: object) -> bool:
    """Whether a value is a GitHub user or organization name. Never raises."""
    return _full_match(_OWNER, value, OWNER_MAX_LENGTH)


def is_repo_name(value: object) -> bool:
    """Whether a value is a repository name every consumer accepts. Never raises."""
    return _full_match(_REPO_NAME, value, REPO_NAME_MAX_LENGTH)


def owner_or_none(value: object) -> str | None:
    """
    Pass a value through only if it is a GitHub user or organization name.

    Copier validates the rendered `default` of a question and aborts the whole
    run when it fails, so a helper must never suggest a value it would reject.
    Returning None lets `copier.yml` render `UNSET` and prompt instead.

    Returns:
        str | None: The value if it is an owner name, otherwise None.
    """
    return str(value) if is_owner(value) else None


def repo_name_or_none(value: object) -> str | None:
    """
    Pass a value through only if it is a valid repository name.

    The repo_name counterpart of `owner_or_none`.

    Returns:
        str | None: The value if it is a repository name, otherwise None.
    """
    return str(value) if is_repo_name(value) else None


EMAIL_HELP = "must be an email address, like `name@example.com`."


def is_email(value: object) -> bool:
    """
    Whether a value is an email address. Never raises, whatever it is handed.

    No deliverability check: it makes DNS lookups, and answering the
    questionnaire must work offline.
    """
    if not isinstance(value, str):
        return False
    try:
        validate_email(value, check_deliverability=False)
    except EmailNotValidError:
        return False
    return True


def email_or_none(value: object) -> str | None:
    """
    Pass a value through only if it is an email address.

    The email counterpart of `owner_or_none`: a suggested default must pass the
    question's own validator.

    Returns:
        str | None: The value if it is an email address, otherwise None.
    """
    return str(value) if is_email(value) else None


def parse_answer[E: StrEnum](kind: type[E], value: str, question: str) -> E:
    """
    Turn a questionnaire answer into the enum member it names.

    Returns:
        E: The member.

    Raises:
        ValueError: If no member has that value - naming the question.
    """
    try:
        return kind(value)
    except ValueError:
        raise ValueError(f"unknown {question} {value!r}") from None
