"""Unit tests for the GitHub username lookup, with the commands faked out."""

import subprocess

import pytest

from blueprint_kit.github import user

GH = ("gh", "api", "user", "--jq", ".login")
EMAIL = ("git", "config", "user.email")
REMOTE = ("git", "remote", "get-url", "origin")
NAME = ("git", "config", "user.name")


@pytest.fixture(autouse=True)
def clear_username_cache() -> None:
    # The lookups are cached per process; each test fakes other commands.
    user.get_default_username.cache_clear()
    user.get_default_email.cache_clear()


def test_capture_strips_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(
        command: tuple[str, ...], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        assert kwargs == {
            "capture_output": True,
            "text": True,
            "check": True,
            "timeout": user.TIMEOUT_SECONDS,
        }
        return subprocess.CompletedProcess(command, 0, stdout="  octocat\n")

    monkeypatch.setattr(subprocess, "run", run)
    assert user._capture(*GH) == "octocat"


@pytest.mark.parametrize(
    "outcome",
    [
        subprocess.CompletedProcess(GH, 0, stdout="\n"),
        subprocess.CalledProcessError(1, GH),
        subprocess.TimeoutExpired(GH, user.TIMEOUT_SECONDS),
        FileNotFoundError("gh"),
    ],
)
def test_capture_failures_return_none(
    monkeypatch: pytest.MonkeyPatch, outcome: object
) -> None:
    def run(command: tuple[str, ...], **kwargs: object) -> object:
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(subprocess, "run", run)
    assert user._capture(*GH) is None


@pytest.mark.parametrize(
    ("outputs", "expected"),
    [
        ({GH: "octocat", EMAIL: "1+other@users.noreply.github.com"}, "octocat"),
        ({EMAIL: "1234+octocat@users.noreply.github.com"}, "octocat"),
        ({EMAIL: "octocat@users.noreply.github.com"}, "octocat"),
        ({EMAIL: "me@example.com", REMOTE: "git@github.com:owner/repo.git"}, "owner"),
        ({REMOTE: "https://github.com/owner/repo"}, "owner"),
        ({REMOTE: "https://gitlab.com/owner/repo", NAME: "Mona Lisa"}, "Mona Lisa"),
        ({}, None),
    ],
)
def test_default_username_fallback_order(
    monkeypatch: pytest.MonkeyPatch,
    outputs: dict[tuple[str, ...], str],
    expected: str | None,
) -> None:
    monkeypatch.setattr(user, "_capture", lambda *command: outputs.get(command))
    assert user.get_default_username() == expected


def test_default_username_is_looked_up_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []

    def capture(*command: str) -> str | None:
        calls.append(command)
        return "octocat"

    monkeypatch.setattr(user, "_capture", capture)
    assert user.get_default_username() == "octocat"
    assert user.get_default_username() == "octocat"
    assert calls == [GH]


@pytest.mark.parametrize(
    ("outputs", "expected"),
    [({EMAIL: "me@example.com"}, "me@example.com"), ({}, None)],
)
def test_default_email(
    monkeypatch: pytest.MonkeyPatch,
    outputs: dict[tuple[str, ...], str],
    expected: str | None,
) -> None:
    monkeypatch.setattr(user, "_capture", lambda *command: outputs.get(command))
    assert user.get_default_email() == expected


def test_default_email_is_looked_up_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []

    def capture(*command: str) -> str | None:
        calls.append(command)
        return "me@example.com"

    monkeypatch.setattr(user, "_capture", capture)
    assert user.get_default_email() == "me@example.com"
    assert user.get_default_email() == "me@example.com"
    assert calls == [EMAIL]
