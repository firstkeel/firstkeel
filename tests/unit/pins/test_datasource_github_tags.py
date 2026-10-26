"""Unit tests for the github-tags datasource - tags and commits, git faked."""

import subprocess
from collections.abc import Iterator
from typing import Any

import pytest
from future_package.pins.datasources import github_tags as remote
from future_package.pins.datasources.github_tags import GitHubLookupError

TAG_OBJECT = "11" * 20
COMMIT = "22" * 20
OLD = "33" * 20
NEWER = "44" * 20
LISTING = (
    f"{OLD}\trefs/tags/v1.9.0\n"
    f"{NEWER}\trefs/tags/v1.10.0\n"
    # The floating major, a pre-release and another tag family.
    f"{NEWER}\trefs/tags/v1\n"
    f"{NEWER}\trefs/tags/v2.0.0-rc.1\n"
    f"{NEWER}\trefs/tags/bundle-v9.9.9\n"
    # An annotated tag: the tag object, then the commit it points at.
    f"{TAG_OBJECT}\trefs/tags/v1.2.3\n"
    f"{COMMIT}\trefs/tags/v1.2.3^{{}}\n"
    # Branches: only their names matter.
    f"{OLD}\trefs/heads/main\n"
    f"{OLD}\trefs/heads/release/v1\n"
)
RELEASE = r"v\d+\.\d+\.\d+"


@pytest.fixture(autouse=True)
def clear_cache() -> Iterator[None]:
    remote._refs.cache_clear()
    yield
    remote._refs.cache_clear()


def install(
    monkeypatch: pytest.MonkeyPatch, result: str | Exception
) -> list[list[str]]:
    """Stand in for subprocess.run: answer with `result`, return the commands run."""
    commands: list[list[str]] = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert kwargs["timeout"] == remote.TIMEOUT_SECONDS
        assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
        assert kwargs["check"] is True
        commands.append(command)
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(command, 0, result, "")

    monkeypatch.setattr(subprocess, "run", run)
    return commands


def test_tags_peel_annotated_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = install(monkeypatch, LISTING)
    assert remote.get_commit("owner/repo", "v1.2.3") == COMMIT
    assert remote.get_commit("owner/repo", "v1.9.0") == OLD
    assert commands == [
        ["git", "ls-remote", "--tags", "--heads", "https://github.com/owner/repo.git"]
    ]


def test_latest_tag_compares_numbers(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = install(monkeypatch, LISTING)
    assert remote.get_latest_tag("owner/repo", RELEASE) == "v1.10.0"
    # One ls-remote serves every question about the repository.
    assert remote.get_commit("owner/repo", "v1.10.0") == NEWER
    assert len(commands) == 1


def test_no_matching_tag_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, LISTING)
    with pytest.raises(GitHubLookupError, match=r"owner/repo has no tag matching"):
        remote.get_latest_tag("owner/repo", r"v3\.\d+\.\d+")


def test_tag_that_cannot_be_a_comment_is_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # git allows `#` in a tag; it would cut the workflow's comment short.
    install(monkeypatch, f"{NEWER}\trefs/tags/v9#x\n{OLD}\trefs/tags/v1\n")
    assert remote.get_latest_tag("owner/repo", r"v.*") == "v1"


def test_branches_are_no_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, LISTING)
    with pytest.raises(GitHubLookupError, match="has no tag 'main'"):
        remote.get_commit("owner/repo", "main")


@pytest.mark.parametrize("ref", ["v1", "v1.2.3", "main", "release/v1"])
def test_require_ref_accepts_tags_and_branches(
    monkeypatch: pytest.MonkeyPatch, ref: str
) -> None:
    install(monkeypatch, LISTING)
    remote.require_ref("owner/repo", ref)


def test_require_ref_names_the_missing_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, LISTING)
    with pytest.raises(GitHubLookupError, match="has no tag or branch 'release/v2'"):
        remote.require_ref("owner/repo", "release/v2")


def test_missing_tag_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, LISTING)
    with pytest.raises(GitHubLookupError, match=r"owner/repo has no tag 'v0.0.1'"):
        remote.get_commit("owner/repo", "v0.0.1")


@pytest.mark.parametrize(
    "repository", ["owner", "owner/repo/sub", "-owner/repo", "owner/re po", ""]
)
def test_malformed_repository_never_reaches_git(
    monkeypatch: pytest.MonkeyPatch, repository: str
) -> None:
    commands = install(monkeypatch, LISTING)
    with pytest.raises(GitHubLookupError, match="not a GitHub repository"):
        remote.get_commit(repository, "v1")
    assert commands == []


@pytest.mark.parametrize(
    "line",
    [
        "not a listing",
        f"{COMMIT}\trefs/pull/1/head",
        f"{'g' * 40}\trefs/tags/v1",
        f"{COMMIT}\trefs/tags/",
    ],
)
def test_malformed_listing_is_an_error(
    monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    install(monkeypatch, f"{line}\n")
    with pytest.raises(GitHubLookupError, match="git ls-remote returned"):
        remote.get_commit("owner/repo", "v1")


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        (
            subprocess.CalledProcessError(
                128, "git", stderr="fatal: repository not found\n"
            ),
            "fatal: repository not found",
        ),
        (subprocess.CalledProcessError(128, "git"), "returned non-zero exit status"),
        (subprocess.TimeoutExpired("git", 30), "timed out"),
        (FileNotFoundError("git"), "git"),
    ],
)
def test_git_failure_names_the_fix(
    monkeypatch: pytest.MonkeyPatch, error: Exception, detail: str
) -> None:
    install(monkeypatch, error)
    with pytest.raises(GitHubLookupError) as raised:
        remote.get_commit("owner/repo", "v1")
    message = str(raised.value)
    assert "couldn't list the tags of owner/repo" in message
    assert detail in message
    assert "Check the network." in message
