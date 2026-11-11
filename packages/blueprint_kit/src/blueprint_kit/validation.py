import keyword
import re
from enum import StrEnum

from email_validator import EmailNotValidError, validate_email


def is_package_name(value: object) -> bool:
    """Accept a single ASCII Python import name, excluding reserved keywords."""
    return (
        isinstance(value, str)
        and value.isascii()
        and value.isidentifier()
        and not keyword.iskeyword(value)
    )


_SLUG = re.compile(r"^[a-z][a-z0-9\-]+$")

SLUG_HELP = "must start with a letter, followed one or more letters, digits or dashes all lowercase."


def is_slug(value: object) -> bool:
    """Whether a value is a valid slug. Never raises, whatever it is handed."""
    return isinstance(value, str) and bool(_SLUG.search(value))


def slug_or_none(value: object) -> str | None:
    """
    Pass a value through only if it is a valid slug.

    Copier validates the rendered `default` of a question and aborts the whole
    run when it fails, so a helper must never suggest a value it would reject.
    Returning None lets `copier.yml` render `UNSET` and prompt instead.

    Returns:
        str | None: The value if it is a valid slug, otherwise None.
    """
    return str(value) if is_slug(value) else None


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

    The email counterpart of `slug_or_none`: a suggested default must pass the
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
