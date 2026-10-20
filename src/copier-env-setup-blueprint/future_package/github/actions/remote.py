# The tags and branches of a GitHub repository, and the commits its tags
# point at, read with `git ls-remote` - git's own protocol rather than the
# REST API, so there is no rate limit to run into and no token to find. copier
# needs git anyway.
# https://git-scm.com/docs/git-ls-remote

import os
import re
import subprocess
from dataclasses import dataclass
from functools import cache

GITHUB = "https://github.com"
TIMEOUT_SECONDS = 30

_SHA = re.compile(r"[0-9a-f]{40}")
# `^{}` marks the peeled line of an annotated tag: the commit the tag object
# points at, listed right after the tag object itself.
_REF = re.compile(r"refs/(?P<kind>tags|heads)/(?P<name>[^\s^]+)(?P<peeled>\^\{\})?")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
# What a tag may be here: it lands verbatim in the workflow's `# tag` comment.
_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,127}")


class ActionLookupError(RuntimeError):
    pass


@dataclass(frozen=True)
class _Refs:
    # Each tag mapped to the SHA of the commit it points at - for an annotated
    # tag the commit, not the tag object, since that is what `uses:` pins.
    tags: dict[str, str]
    branches: frozenset[str]


def _ls_remote(repository: str) -> str:
    # No terminal prompt: a repository that doesn't exist - or is private -
    # fails instead of waiting for credentials nobody will type. Tags and
    # branches only: a bare ls-remote also lists every pull request's refs.
    result = subprocess.run(  # noqa: S603 - a fixed command, the repository checked
        ["git", "ls-remote", "--tags", "--heads", f"{GITHUB}/{repository}.git"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=TIMEOUT_SECONDS,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return result.stdout


@cache
def _refs(repository: str) -> _Refs:
    """
    List a repository's tags and branches.

    Cached, so a repository is only asked once however many refs it's asked
    about.

    Returns:
        _Refs: The tags, with their commits, and the branch names.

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
    branches: set[str] = set()
    for line in listing.splitlines():
        sha, _, ref = line.partition("\t")
        match = _REF.fullmatch(ref)
        if match is None or not _SHA.fullmatch(sha):
            raise ActionLookupError(f"git ls-remote returned {line!r} for {repository}")
        if match["kind"] == "heads":
            branches.add(match["name"])
        else:
            (peeled if match["peeled"] else direct)[match["name"]] = sha
    tags = {tag: peeled.get(tag, sha) for tag, sha in direct.items()}
    return _Refs(tags, frozenset(branches))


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
        for tag in _refs(repository).tags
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
        return _refs(repository).tags[tag]
    except KeyError:
        raise ActionLookupError(f"{repository} has no tag {tag!r}.") from None


def require_ref(repository: str, ref: str) -> None:
    """
    Make sure a repository has a tag or branch of some name.

    Raises:
        ActionLookupError: If the repository can't be reached or has neither.
    """
    refs = _refs(repository)
    if ref not in refs.tags and ref not in refs.branches:
        raise ActionLookupError(f"{repository} has no tag or branch {ref!r}.")
