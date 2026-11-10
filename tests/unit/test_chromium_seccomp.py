"""Unit tests for Chromium's seccomp profile - .devcontainer/chromium-seccomp.json."""

import io
import json
import shlex
from contextlib import nullcontext
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.error import HTTPError

import pytest

from blueprint_kit.components import chromium_seccomp as seccomp
from tests.paths import TEMPLATE

DOCKER_DEFAULT: dict[str, Any] = {
    "defaultAction": "SCMP_ACT_ERRNO",
    "defaultErrnoRet": 1,
    "archMap": [
        {"architecture": "SCMP_ARCH_X86_64", "subArchitectures": ["SCMP_ARCH_X86"]}
    ],
    "syscalls": [
        {"names": ["read", "write"], "action": "SCMP_ACT_ALLOW"},
        {
            "names": ["unshare"],
            "action": "SCMP_ACT_ALLOW",
            "includes": {"caps": ["CAP_SYS_ADMIN"]},
        },
    ],
}


def test_the_profile_is_dockers_plus_the_user_namespace_rule() -> None:
    profile = seccomp.chromium_profile(DOCKER_DEFAULT)

    assert {key: profile[key] for key in profile if key != "syscalls"} == {
        key: DOCKER_DEFAULT[key] for key in DOCKER_DEFAULT if key != "syscalls"
    }
    assert profile["syscalls"] == [
        *DOCKER_DEFAULT["syscalls"],
        dict(seccomp.USER_NAMESPACES),
    ]
    # Built from itself, it stays the same: the rule is never added twice.
    assert seccomp.chromium_profile(profile) == profile


@pytest.mark.parametrize(
    "docker_default",
    [
        {**DOCKER_DEFAULT, "defaultAction": "SCMP_ACT_ALLOW"},
        {"defaultAction": "SCMP_ACT_ERRNO"},
        {"defaultAction": "SCMP_ACT_ERRNO", "syscalls": {}},
    ],
)
def test_a_profile_that_doesnt_deny_by_default_is_refused(
    docker_default: dict[str, Any],
) -> None:
    with pytest.raises(seccomp.SeccompProfileError, match="denies by default"):
        seccomp.chromium_profile(docker_default)


def test_serialize_lays_json_out_as_prettier_does() -> None:
    profile = {
        "empty": {},
        "none": [],
        "short": ["a", "b"],
        "long": ["x" * 30, "y" * 30, "z" * 30],
        "rules": [{"names": ["clone"], "n": 1}],
    }

    assert seccomp.serialize(profile) == (
        "{\n"
        '  "empty": {},\n'
        '  "none": [],\n'
        '  "short": ["a", "b"],\n'
        '  "long": [\n'
        f'    "{"x" * 30}",\n'
        f'    "{"y" * 30}",\n'
        f'    "{"z" * 30}"\n'
        "  ],\n"
        '  "rules": [\n'
        "    {\n"
        '      "names": ["clone"],\n'
        '      "n": 1\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )


def test_an_array_that_just_fits_stays_on_one_line() -> None:
    # 80 columns exactly: two of indentation, the key, the array, the comma.
    first, second = "a" * 32, "b" * 32
    line = f'  "k": ["{first}", "{second}"],'
    assert len(line) == seccomp.PRINT_WIDTH
    assert line in seccomp.serialize({"k": [first, second], "after": 1}).splitlines()
    # One character more and it breaks.
    text = seccomp.serialize({"k": [first, second + "b"], "after": 1})
    assert '  "k": [' in text.splitlines()


def test_the_committed_profile_is_built_by_this_module() -> None:
    # Offline: rebuilding the template's profile from its own rules changes
    # nothing - so it is Docker's profile with exactly the one rule added, laid
    # out as the generated project's prettier wants it.
    text = seccomp.profile_file(TEMPLATE).read_text()
    profile = json.loads(text)
    assert seccomp.serialize(seccomp.chromium_profile(profile)) == text
    assert profile["syscalls"][-1] == seccomp.USER_NAMESPACES
    assert profile["defaultAction"] == "SCMP_ACT_ERRNO"
    allowed_by_us = [
        rule for rule in profile["syscalls"] if rule == seccomp.USER_NAMESPACES
    ]
    assert len(allowed_by_us) == 1


def fake_docker_default(monkeypatch: pytest.MonkeyPatch, payload: object) -> None:
    monkeypatch.setattr(seccomp, "fetch_docker_default", lambda: payload)


def run_main(
    capsys: pytest.CaptureFixture[str], template: Path, *argv: str
) -> tuple[int, str]:
    status = seccomp.main([*argv, "--template", str(template)])
    return status, capsys.readouterr().out


def stale_profile(template: Path) -> Path:
    """Give a template directory a profile that is out of date."""
    profile_file = seccomp.profile_file(template)
    profile_file.parent.mkdir(parents=True)
    profile_file.write_text("{}\n")
    return profile_file


def test_main_writes_the_profile(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    fake_docker_default(monkeypatch, DOCKER_DEFAULT)
    profile_file = stale_profile(tmp_path)

    assert run_main(capsys, tmp_path) == (
        0,
        "Updated chromium-seccomp.json - review and commit the diff.\n",
    )
    expected = seccomp.serialize(seccomp.chromium_profile(DOCKER_DEFAULT))
    assert profile_file.read_text() == expected
    assert run_main(capsys, tmp_path, "--check") == (
        0,
        "chromium-seccomp.json is up to date.\n",
    )


def test_check_reports_without_writing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    fake_docker_default(monkeypatch, DOCKER_DEFAULT)
    profile_file = stale_profile(tmp_path)

    assert run_main(capsys, tmp_path, "--check") == (
        1,
        "chromium-seccomp.json is out of date.\n",
    )
    assert profile_file.read_text() == "{}\n"


@pytest.mark.parametrize("argv", [[], ["--check"]])
def test_main_refuses_a_template_without_the_profile(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    argv: list[str],
) -> None:
    # A wrong --template must not leave a new profile where no template reads
    # it - and it fails before fetching anything.
    def fetch() -> object:
        raise AssertionError("fetched before checking the target")

    monkeypatch.setattr(seccomp, "fetch_docker_default", fetch)

    with pytest.raises(SystemExit) as exit_info:
        seccomp.main([*argv, "--template", str(tmp_path)])

    assert exit_info.value.code == 2
    err = capsys.readouterr().err
    assert f"{seccomp.profile_file(tmp_path)} not found" in err
    assert "--template must name the template directory" in err
    assert f"git checkout -- {shlex.quote(str(seccomp.profile_file(tmp_path)))}`" in err
    assert not (tmp_path / ".devcontainer").exists()


def test_fetch_reads_dockers_default(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    def urlopen(url: str, timeout: float) -> Any:
        asked.append((url, timeout))
        body = json.dumps(DOCKER_DEFAULT).encode()
        return nullcontext(SimpleNamespace(read=lambda: body))

    monkeypatch.setattr(seccomp, "urlopen", urlopen)

    assert seccomp.fetch_docker_default() == DOCKER_DEFAULT
    assert asked == [(seccomp.DOCKER_DEFAULT_URL, seccomp.TIMEOUT_SECONDS)]


def test_fetch_closes_a_failed_response(monkeypatch: pytest.MonkeyPatch) -> None:
    body = io.BytesIO(b"Not Found")
    error = HTTPError(seccomp.DOCKER_DEFAULT_URL, 404, "Not Found", Message(), body)

    def urlopen(url: str, timeout: float) -> Any:
        raise error

    monkeypatch.setattr(seccomp, "urlopen", urlopen)

    with pytest.raises(HTTPError):
        seccomp.fetch_docker_default()
    assert body.closed
