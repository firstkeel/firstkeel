# The one rule every datasource picks a `track`ed version by - pins.toml's
# `track` means the same whatever registry the pin comes from.

import re
from collections.abc import Iterable


def version_key(version: str) -> tuple[int, ...]:
    """Order versions by the numbers in them, so `0.13.10` beats `0.13.9`."""
    return tuple(int(number) for number in re.findall(r"\d+", version))


def newest_matching(
    versions: Iterable[str], pattern: str, allowed: re.Pattern[str]
) -> str | None:
    """
    Pick the newest version a `track` pattern matches.

    The whole version has to match, which is how the pattern keeps out what
    isn't a release - pre-releases, variants, floating tags. So does
    `allowed`: the shape a version must have to land verbatim in a file.

    Returns:
        str | None: The newest match, or None when nothing matches.
    """
    matching = re.compile(pattern)
    candidates = [
        version
        for version in versions
        if matching.fullmatch(version) and allowed.fullmatch(version)
    ]
    return max(candidates, key=version_key, default=None)
