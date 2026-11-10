import re
import subprocess
from functools import cache

# `gh api user` goes over the network: a stalled connection must not hang copier.
TIMEOUT_SECONDS = 10

_NOREPLY_EMAIL = re.compile(
    r"^(?:\d+\+)?(?P<login>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)@users\.noreply\.github\.com$"
)
_REMOTE_OWNER = re.compile(
    r"github\.com[:/](?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)/"
)


def _capture(*command: str) -> str | None:
    """Run a command, returning its stripped stdout, or None if it failed or hung."""
    try:
        # S603: only ever called with the fixed commands below, never user input.
        result = subprocess.run(  # noqa: S603
            command, capture_output=True, text=True, check=True, timeout=TIMEOUT_SECONDS
        )
    except subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError:
        return None
    return result.stdout.strip() or None


def _from_gh_cli() -> str | None:
    """Return the authenticated GitHub login, straight from the API."""
    return _capture("gh", "api", "user", "--jq", ".login")


def _from_noreply_email() -> str | None:
    """GitHub's privacy email embeds the login: `1234+octocat@users.noreply.github.com`."""
    email = _capture("git", "config", "user.email")
    match = _NOREPLY_EMAIL.match(email) if email else None
    return match.group("login") if match else None


def _from_remote_url() -> str | None:
    """Return the surrounding repo's owner, which is only ever a guess at the target."""
    url = _capture("git", "remote", "get-url", "origin")
    match = _REMOTE_OWNER.search(url) if url else None
    return match.group("owner") if match else None


def _from_git_config() -> str | None:
    """Return the local Git display name: free text, only sometimes a login."""
    return _capture("git", "config", "user.name")


@cache
def get_default_username() -> str | None:
    """
    Get the GitHub username, since Git itself only knows the display name.

    Tries, in order: the `gh` CLI, a `@users.noreply.github.com` commit email,
    the `origin` remote's owner, and the local `user.name` display name.
    Cached, so copier rendering the default more than once looks it up once.

    Returns:
        str | None: The GitHub username, or None if no source knows it.
    """
    for source in (
        _from_gh_cli,
        _from_noreply_email,
        _from_remote_url,
        _from_git_config,
    ):
        username = source()
        if username:
            return username
    return None


@cache
def get_default_email() -> str | None:
    """
    Get the local Git commit email.

    Cached, so copier rendering the default more than once looks it up once.

    Returns:
        str | None: The `user.email` Git setting, or None if it is not set.
    """
    return _capture("git", "config", "user.email")
