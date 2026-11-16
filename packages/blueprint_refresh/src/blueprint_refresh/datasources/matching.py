# Shared by every datasource, so `track` means the same for each registry.

import re
from collections.abc import Iterable


def version_key(version: str) -> tuple[int, ...]:
    """Order versions by the numbers in them, so `0.13.10` beats `0.13.9`."""
    return tuple(int(number) for number in re.findall(r"\d+", version))


def fits(version: str, pattern: str) -> bool:
    """
    Tell whether a version is one a `track` pattern lets a pin stand at.

    The whole version has to match, which is how the pattern keeps out what
    isn't a release - pre-releases, variants, floating tags.
    """
    return re.fullmatch(pattern, version) is not None


def newest_matching(
    versions: Iterable[str], pattern: str, allowed: re.Pattern[str]
) -> str | None:
    """
    Pick the newest version a `track` pattern matches.

    It must also fit `allowed`: the shape a version must have to land
    verbatim in a file.

    Returns:
        str | None: The newest match, or None when nothing matches.
    """
    candidates = [
        version
        for version in versions
        if fits(version, pattern) and allowed.fullmatch(version)
    ]
    return max(candidates, key=version_key, default=None)
