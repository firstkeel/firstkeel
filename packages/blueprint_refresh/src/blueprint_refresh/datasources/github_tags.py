# `git ls-remote` rather than the REST API: no rate limit, no token.
# https://git-scm.com/docs/git-ls-remote

import os
import re
import subprocess
from functools import cache

from blueprint_refresh.datasources.matching import newest_matching

GITHUB = "https://github.com"
TIMEOUT_SECONDS = 30

_SHA = re.compile(r"[0-9a-f]{40}")
# `^{}` marks the peeled line of an annotated tag: the commit the tag object
# points at, listed right after the tag object itself.
_REF = re.compile(r"refs/tags/(?P<name>[^\s^]+)(?P<peeled>\^\{\})?")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
# It lands verbatim in the workflow's `# tag` comment.
_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,127}")


class GitHubLookupError(RuntimeError):
    pass


def _ls_remote(repository: str) -> str:
    # No terminal prompt: a missing or private repository fails instead of
    # waiting for credentials. Tags only, not branches or every PR's refs.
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
        dict[str, str]: Each tag's commit. Annotated tags map to the commit,
            not the tag object: that's what `uses:` pins.

    Raises:
        GitHubLookupError: If git can't reach the repository, or answers in a
            shape it shouldn't.
    """
    if not _REPOSITORY.fullmatch(repository):
        raise GitHubLookupError(f"not a GitHub repository: {repository!r}")
    try:
        listing = _ls_remote(repository)
    except (subprocess.SubprocessError, OSError) as error:
        detail = (
            error.stderr.strip()
            if isinstance(error, subprocess.CalledProcessError) and error.stderr
            else str(error)
        )
        raise GitHubLookupError(
            f"couldn't list the tags of {repository} ({detail}). Check the network."
        ) from error
    direct: dict[str, str] = {}
    peeled: dict[str, str] = {}
    for line in listing.splitlines():
        sha, _, ref = line.partition("\t")
        match = _REF.fullmatch(ref)
        if match is None or not _SHA.fullmatch(sha):
            raise GitHubLookupError(f"git ls-remote returned {line!r} for {repository}")
        (peeled if match["peeled"] else direct)[match["name"]] = sha
    return {tag: peeled.get(tag, sha) for tag, sha in direct.items()}


def get_latest_tag(repository: str, pattern: str) -> str:
    """
    Look up the newest tag of a repository that matches a pattern.

    See newest_matching() for what "newest" and "matches" mean - the
    pattern is how a major-only `v4` and other tag families stay out.

    Returns:
        str: The tag, e.g. `v7.0.1`.

    Raises:
        GitHubLookupError: If the repository can't be reached or has no tag
            matching. There is no fallback on purpose: a made-up tag would
            pin a release nobody chose.
    """
    tag = newest_matching(_tags(repository), pattern, _TAG)
    if tag is None:
        raise GitHubLookupError(f"{repository} has no tag matching {pattern!r}.")
    return tag


def get_commit(repository: str, tag: str) -> str:
    """
    Look up the commit a tag of a repository currently points at.

    Returns:
        str: The commit's full 40-digit SHA.

    Raises:
        GitHubLookupError: If the repository can't be reached or has no such
            tag.
    """
    try:
        return _tags(repository)[tag]
    except KeyError:
        raise GitHubLookupError(f"{repository} has no tag {tag!r}.") from None
