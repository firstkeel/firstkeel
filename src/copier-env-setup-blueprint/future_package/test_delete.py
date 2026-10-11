from future_package import validation


def test_bad_reply_func(name: str | None = None) -> str | None:
    """
    Suggest a default for `test_bad_reply`, deliberately from a bad value.

    `"a"` fails the slug validator (which needs at least two characters), so the
    guard drops it and the question is asked with no default instead of the run
    crashing. Must stay pure: Copier renders each default more than once.

    Returns:
        str | None: A valid slug, or None when there is nothing valid to suggest.
    """
    return validation.slug_or_none("a")
