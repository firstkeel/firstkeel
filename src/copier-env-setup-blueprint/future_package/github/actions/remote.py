# The tags of a GitHub repository and the commits they point at, read with
# `git ls-remote` - git's own protocol rather than the REST API, so there is
# no rate limit to run into and no token to find. copier needs git anyway.
# https://git-scm.com/docs/git-ls-remote

import os
import re
import subprocess
from functools import cache

GITHUB = "https://github.com"
TIMEOUT_SECONDS = 30

_SHA = re.compile(r"[0-9a-f]{40}")
# `^{}` marks the peeled line of an annotated tag: the commit the tag object
# points at, listed right after the tag object itself.
_TAG_REF = re.compile(r"refs/tags/(?P<tag>[^\s^]+)(?P<peeled>\^\{\})?")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
# What a tag may be here: it lands verbatim in the workflow's `# tag` comment.
_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,127}")


class ActionLookupError(RuntimeError):
    pass


def _ls_remote(repository: str) -> str:
    # No terminal prompt: a repository that doesn't exist - or is private -
    # fails instead of waiting for credentials nobody will type.
    result = subprocess.run(  # noqa: S603 - a fixed command, the repository checked
        ["git", "ls-remote", "--tags", f"{GITHUB}/{repository}.git"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=TIMEOUT_SECONDS,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return result.stdout


@cache
def _tags(repository: str) -> dict[str, str]:
    """
    List a repository's tags.

    Cached, so a repository is only asked once however many tags it's asked
    about.

    Returns:
        dict[str, str]: Each tag mapped to the SHA of the commit it points at
            - for an annotated tag, the commit, not the tag object, since that
            is what `uses:` has to pin.

    Raises:
        ActionLookupError: If git can't reach the repository, or answers in a
            shape it shouldn't.
    """
    if not _REPOSITORY.fullmatch(repository):
        raise ActionLookupError(f"not a GitHub repository: {repository!r}")
    try:
        listing = _ls_remote(repository)
    except (subprocess.SubprocessError, OSError) as error:
        detail = (
            error.stderr.strip()
            if isinstance(error, subprocess.CalledProcessError) and error.stderr
            else str(error)
        )
        raise ActionLookupError(
            f"couldn't list the tags of {repository} ({detail}). Check the "
            "network, or answer version_source with 'cached'."
        ) from error
    direct: dict[str, str] = {}
    peeled: dict[str, str] = {}
    for line in listing.splitlines():
        sha, _, ref = line.partition("\t")
        match = _TAG_REF.fullmatch(ref)
        if match is None or not _SHA.fullmatch(sha):
            raise ActionLookupError(f"git ls-remote returned {line!r} for {repository}")
        (peeled if match["peeled"] else direct)[match["tag"]] = sha
    return {tag: peeled.get(tag, sha) for tag, sha in direct.items()}


def _version_key(tag: str) -> tuple[int, ...]:
    return tuple(int(number) for number in re.findall(r"\d+", tag))


def get_latest_tag(repository: str, pattern: str) -> str:
    """
    Look up the newest tag of a repository that matches a pattern.

    "Newest" compares the numbers in the tags, so `v4.37.10` beats `v4.37.9`.
    The whole tag has to match, which is how the pattern keeps out what
    isn't a release - the floating `v4`, pre-releases, other tag families.

    Returns:
        str: The tag, e.g. `v7.0.1`.

    Raises:
        ActionLookupError: If the repository can't be reached or has no tag
            matching. There is no fallback on purpose: a made-up tag would
            pin an action nobody chose.
    """
    matching = re.compile(pattern)
    tags = [
        tag
        for tag in _tags(repository)
        if matching.fullmatch(tag) and _TAG.fullmatch(tag)
    ]
    if not tags:
        raise ActionLookupError(f"{repository} has no tag matching {pattern!r}.")
    return max(tags, key=_version_key)


def get_commit(repository: str, tag: str) -> str:
    """
    Look up the commit a tag of a repository currently points at.

    Returns:
        str: The commit's full 40-digit SHA.

    Raises:
        ActionLookupError: If the repository can't be reached or has no such
            tag.
    """
    try:
        return _tags(repository)[tag]
    except KeyError:
        raise ActionLookupError(f"{repository} has no tag {tag!r}.") from None
