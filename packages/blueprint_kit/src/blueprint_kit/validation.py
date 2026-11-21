import keyword
import re
import unicodedata
from enum import StrEnum

from email_validator import EmailNotValidError, validate_email

from blueprint_kit.quoting import markdown_text
from blueprint_kit.text import LINE_LENGTH, display_width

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


# The name heads `# <name> documentation`, which rumdl's MD013 measures and
# reflow_text can't wrap. The length counts the name as the heading spells it,
# with markdown_text's escapes, in rumdl's display columns.
PROJECT_NAME_MAX_LENGTH = LINE_LENGTH - len("#  documentation")
# Unicode letters, digits and combining marks, plus punctuation that is plain
# text in Markdown, JSON and Python alike: no quote but the apostrophe, no
# backslash, no Markdown markup. One list for every format the name lands in -
# READMEs, devcontainer.json, the FastAPI title, the marimo notebook - so a new
# use of the name is safe as long as it is escaped for its own format.
_NAME_CATEGORIES = frozenset("LNM")
_NAME_PUNCTUATION = frozenset("-.,'&()+:!?/")
# The name ends the README's `# <name>` heading, and rumdl's MD026 rejects a
# heading that ends in one of these.
_HEADING_END_PUNCTUATION = (".", ",", ";", ":", "!")

PROJECT_NAME_HELP = (
    "must be words of letters, digits and the punctuation "
    f"{' '.join(sorted(_NAME_PUNCTUATION))}, separated by single spaces, not "
    f"ending in {' '.join(_HEADING_END_PUNCTUATION)}, and at most "
    f"{PROJECT_NAME_MAX_LENGTH} characters - it heads the generated Markdown, "
    "where rumdl rejects a longer heading or one ending in punctuation, and it "
    "is written into JSON and Python files, where quotes and backslashes "
    "would need escaping. rumdl counts columns: a wide (CJK) character counts "
    "two, and a `www.` or `://` one more, for the escape that keeps the "
    "heading from being a bare URL."
)


def _is_name_char(char: str) -> bool:
    return unicodedata.category(char)[0] in _NAME_CATEGORIES or (
        char in _NAME_PUNCTUATION
    )


def is_project_name(value: object) -> bool:
    """Whether a value is a project name every generated file can hold. Never raises."""
    if not isinstance(value, str) or value.endswith(_HEADING_END_PUNCTUATION):
        return False
    # Empty words are the leading, trailing and doubled spaces.
    words = value.split(" ")
    return (
        all(words)
        and all(_is_name_char(char) for word in words for char in word)
        and display_width(markdown_text(value)) <= PROJECT_NAME_MAX_LENGTH
    )


PROJECT_DESCRIPTION_MAX_LENGTH = 350

PROJECT_DESCRIPTION_HELP = (
    "must be one line, not blank, of at most "
    f"{PROJECT_DESCRIPTION_MAX_LENGTH} characters, without tabs, control or "
    "invisible formatting characters - the limit is GitHub's for a repository "
    "description, which scripts/setup_git sets; the README's paragraph can't be "
    "empty; and a line break or bidirectional override would reshape the "
    "Markdown and code it is written into."
)


def is_project_description(value: object) -> bool:
    """
    Whether a value is a one-line, non-blank description of a usable length.

    Never raises.

    Any printable text: each file escapes it for its own format. isprintable()
    rejects line breaks, tabs, no-break spaces, zero-width and bidirectional
    control characters - the ones that would reshape a Markdown paragraph, or
    hide what a line says (Trojan Source).
    """
    return (
        isinstance(value, str)
        and len(value) <= PROJECT_DESCRIPTION_MAX_LENGTH
        and value.isprintable()
        and value.strip() != ""
    )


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
