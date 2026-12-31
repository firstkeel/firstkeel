from datetime import UTC, datetime


def current_year() -> int:
    """
    Return the current year, for the copyright lines in LICENSE and NOTICE.

    `copier update` renders the old and the new template version on the same
    day, so the year a project was generated with stays put.
    """
    return datetime.now(UTC).year
