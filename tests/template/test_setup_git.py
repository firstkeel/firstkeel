"""Run scripts/setup_git on a copy of a render - git init, identity, origin, hooks, initial commit, GitHub repository, push and dev branch, never overwriting."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.rendering import Rendered

EMAIL = "owner@example.com"  # tests.rendering's target_email answer
NAME = "sample-owner"  # and its target_name
REPOSITORY = "sample-owner/sample-project"  # and its repo_name
ORIGIN = f"https://github.com/{REPOSITORY}"
TOKEN = "forwarded-token"  # what the credential helper hands git
# What `git init` writes on a Windows filesystem, which can't store the bit -
# from the environment, so the script's own `git init` runs.
FILEMODE_OFF = {
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "core.filemode",
    "GIT_CONFIG_VALUE_0": "false",
}

# Stands in for gh: GitHub is a directory of bare repositories, and every call
# is logged with the token it ran with.
FAKE_GH = """#!/bin/sh
printf '%s|%s\\n' "$GH_TOKEN" "$*" >> "$FAKE_GH_LOG"
case "$1 $2" in
  "repo view") test -d "$FAKE_GITHUB/$3" ;;
  "repo create")
    if [ -n "${FAKE_GH_REFUSE-}" ]; then echo "HTTP 403" >&2; exit 1; fi
    git init --quiet --bare "$FAKE_GITHUB/$3" ;;
  *) exit 2 ;;
esac
"""

# Stands in for the Dev Containers credential helper.
CREDENTIAL_HELPER = f"""#!/bin/sh
[ "$1" = get ] && printf 'username=sample-owner\\npassword={TOKEN}\\n'
exit 0
"""


def executable(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(0o755)


@pytest.fixture
def git_env(tmp_path: Path) -> dict[str, str]:
    """An environment of the test's own: empty global git config, fake GitHub."""
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    executable(bin_dir / "gh", FAKE_GH)
    executable(bin_dir / "credential-helper", CREDENTIAL_HELPER)
    (tmp_path / "github").mkdir()
    global_config = home / ".gitconfig"
    # https://github.com/ pushes land in the fake GitHub's bare repositories.
    global_config.write_text(
        f'[url "{tmp_path / "github"}/"]\n'
        "\tinsteadOf = https://github.com/\n"
        "[credential]\n"
        f"\thelper = {bin_dir / 'credential-helper'}\n"
    )
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    return {
        **env,
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": str(global_config),
        "GIT_CONFIG_NOSYSTEM": "1",
        "PATH": f"{bin_dir}{os.pathsep}{env['PATH']}",
        # The agents' read-only token: gh must never run with it.
        "GH_TOKEN": "agents-token",
        "FAKE_GH_LOG": str(tmp_path / "gh.log"),
        "FAKE_GITHUB": str(tmp_path / "github"),
    }


def copy_of(rendered: Rendered, destination: Path, *answers: str) -> Path:
    # The shared render must stay read-only: the script writes .git into it.
    project = destination / "project"
    shutil.copytree(rendered(*answers), project)
    return project


def run(command: list[str], cwd: Path, env: dict[str, str]) -> str:
    result = subprocess.run(
        command, cwd=cwd, env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def setup_git(
    project: Path, env: dict[str, str], cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(project / "scripts/setup_git")],
        cwd=cwd or project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def local_config(project: Path, env: dict[str, str], key: str) -> str:
    result = subprocess.run(
        ["git", "config", "--local", "--get", key],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip()


def gh_calls(env: dict[str, str]) -> list[str]:
    log = Path(env["FAKE_GH_LOG"])
    return log.read_text().splitlines() if log.exists() else []


def github_repository(env: dict[str, str]) -> Path:
    return Path(env["FAKE_GITHUB"]) / REPOSITORY


def current_branch(project: Path, env: dict[str, str]) -> str:
    return run(["git", "symbolic-ref", "--short", "HEAD"], project, env)


def upstream_of(project: Path, env: dict[str, str], branch: str) -> str:
    return run(
        ["git", "rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}"], project, env
    )


def test_initializes_main_with_the_answers(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    # From another directory too: the script works from the project root.
    result = setup_git(project, git_env, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert run(["git", "rev-parse", "--verify", "main"], project, git_env)
    assert local_config(project, git_env, "user.email") == EMAIL
    assert local_config(project, git_env, "user.name") == NAME
    assert local_config(project, git_env, "remote.origin.url") == ORIGIN
    # On now, not only after the dev container's next rebuild.
    assert local_config(project, git_env, "core.hooksPath") == ".githooks"
    # Never committed: it only holds the answers, for a one-off run.
    run(["git", "check-ignore", "--quiet", "scripts/setup_git"], project, git_env)
    # Counted in what the README shows - HTML comments render as nothing.
    readme = re.sub(
        r"<!--.*?-->", "", (project / "README.md").read_text(), flags=re.DOTALL
    )
    assert readme.count("scripts/setup_git") == 1


def test_commits_creates_a_private_repository_and_pushes(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path, "repository_visibility=public")
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert run(["git", "log", "--format=%s"], project, git_env) == "Initial commit"
    # Everything but the git-ignored script is in it.
    assert run(["git", "status", "--porcelain"], project, git_env) == ""
    assert "scripts/setup_git" not in run(["git", "ls-files"], project, git_env)
    view, create = gh_calls(git_env)
    # gh ran with git's credential, never the agents' GH_TOKEN.
    assert view == f"{TOKEN}|repo view {REPOSITORY}"
    # Private although the answer was public, for now.
    assert create.startswith(f"{TOKEN}|repo create {REPOSITORY} --private ")
    head = run(["git", "rev-parse", "HEAD"], project, git_env)
    remote = github_repository(git_env)
    assert run(["git", "rev-parse", "main"], remote, git_env) == head
    assert upstream_of(project, git_env, "main") == "origin/main"
    # Then on dev, branched from main and pushed after it.
    assert current_branch(project, git_env) == "dev"
    assert run(["git", "rev-parse", "dev"], remote, git_env) == head
    assert upstream_of(project, git_env, "dev") == "origin/dev"
    # main went first: GitHub makes the first pushed branch the default one.
    assert result.stdout.index("pushed main") < result.stdout.index("pushed dev")


@pytest.mark.parametrize(
    "answers", [(), ("project_type=python-package",)], ids=["default", "package"]
)
def test_without_filemode_marks_the_template_executables(
    rendered: Rendered,
    tmp_path: Path,
    git_env: dict[str, str],
    answers: tuple[str, ...],
) -> None:
    # The package type renders scripts/check_build, the default doesn't.
    project = copy_of(rendered, tmp_path, *answers)
    # Executable on disk, but not one of the template's: left alone.
    executable(project / "scripts/mine", "#!/bin/sh\n")
    result = setup_git(project, {**git_env, **FILEMODE_OFF})
    assert result.returncode == 0, result.stderr
    assert "core.filemode is off here" in result.stdout
    tree = run(["git", "ls-tree", "-r", "HEAD"], project, git_env)
    committed = {}
    for line in tree.splitlines():
        info, path = line.split("\t", 1)
        committed[path] = info.split()[0]
    marked = {path for path, mode in committed.items() if mode == "100755"}
    # The modes copier rendered from the template's git index - this copy is
    # on a Linux disk, which keeps them. A rendered name executable_paths()
    # gets wrong fails here.
    rendered_executables = {
        path
        for path in committed.keys() - {"scripts/mine"}
        if os.access(project / path, os.X_OK)
    }
    assert marked == rendered_executables
    assert committed["scripts/mine"] == "100644"


def test_with_filemode_on_says_nothing_about_modes(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert "core.filemode" not in result.stdout
    assert "Nothing specified" not in result.stderr


def test_a_second_run_changes_nothing(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    assert setup_git(project, git_env).returncode == 0
    config = (project / ".git/config").read_text()
    head = run(["git", "rev-parse", "HEAD"], project, git_env)
    calls = len(gh_calls(git_env))
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert "skipping 'git init'" in result.stdout
    assert "the repository has commits already" in result.stdout
    assert "not pushing" in result.stdout
    assert current_branch(project, git_env) == "dev"
    assert (project / ".git/config").read_text() == config
    assert run(["git", "rev-parse", "HEAD"], project, git_env) == head
    assert [call.split("|")[1] for call in gh_calls(git_env)[calls:]] == [
        f"repo view {REPOSITORY}"
    ]


def test_keeps_an_existing_repository_and_identity(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    run(["git", "init", "--initial-branch=trunk"], project, git_env)
    run(["git", "config", "user.email", "local@example.com"], project, git_env)
    run(["git", "config", "--global", "user.name", "Global Name"], project, git_env)
    fork = "https://github.com/someone-else/fork"
    run(["git", "remote", "add", "origin", fork], project, git_env)
    run(["git", "config", "core.hooksPath", "my-hooks"], project, git_env)
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert current_branch(project, git_env) == "trunk"
    assert local_config(project, git_env, "user.email") == "local@example.com"
    # The global name wins: none is written into the repository.
    assert local_config(project, git_env, "user.name") == ""
    assert "keeping user.name - already set in file:" in result.stdout
    assert local_config(project, git_env, "remote.origin.url") == fork
    assert local_config(project, git_env, "core.hooksPath") == "my-hooks"
    # Somebody else's origin: nothing created on GitHub, nothing pushed.
    assert "creating and pushing to GitHub left to you" in result.stdout
    assert gh_calls(git_env) == []
    assert not (Path(git_env["FAKE_GITHUB"]) / "someone-else").exists()


def test_keeps_an_existing_dev_branch_and_stays_on_main(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    run(["git", "init", "--quiet", "--initial-branch=main"], project, git_env)
    run(["git", "config", "user.email", EMAIL], project, git_env)
    run(["git", "config", "user.name", NAME], project, git_env)
    run(["git", "add", "--all"], project, git_env)
    run(["git", "commit", "--quiet", "--no-verify", "-m", "first"], project, git_env)
    run(["git", "branch", "dev"], project, git_env)
    (project / "on-main.txt").write_text("later\n")
    run(["git", "add", "on-main.txt"], project, git_env)
    run(["git", "commit", "--quiet", "--no-verify", "-m", "second"], project, git_env)
    dev = run(["git", "rev-parse", "dev"], project, git_env)
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert "keeping the dev branch - it exists already" in result.stdout
    assert current_branch(project, git_env) == "main"
    # Not moved to main's tip, but pushed and tracked like main.
    assert run(["git", "rev-parse", "dev"], project, git_env) == dev
    assert run(["git", "rev-parse", "dev"], github_repository(git_env), git_env) == dev
    assert upstream_of(project, git_env, "dev") == "origin/dev"


def test_another_branch_gets_no_dev_branch(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    run(["git", "init", "--quiet", "--initial-branch=trunk"], project, git_env)
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert current_branch(project, git_env) == "trunk"
    assert upstream_of(project, git_env, "trunk") == "origin/trunk"
    assert run(["git", "branch", "--list", "dev"], project, git_env) == ""
    branches = ["git", "branch", "--format=%(refname:short)"]
    assert run(branches, github_repository(git_env), git_env) == "trunk"


def test_a_global_hooks_path_does_not_switch_the_hooks_off(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    run(
        ["git", "config", "--global", "core.hooksPath", "/elsewhere"], tmp_path, git_env
    )
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert local_config(project, git_env, "core.hooksPath") == ".githooks"


def test_its_own_commit_and_push_skip_the_hooks(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    # Hooks that always fail: the script's commit and push must not run them.
    for hook in ["pre-commit", "pre-push"]:
        executable(project / ".githooks" / hook, "#!/bin/sh\nexit 1\n")
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    head = run(["git", "rev-parse", "HEAD"], project, git_env)
    remote = github_repository(git_env)
    assert run(["git", "rev-parse", "main"], remote, git_env) == head
    # And they are live for the commits after it.
    (project / "new.txt").write_text("new\n")
    run(["git", "add", "new.txt"], project, git_env)
    commit = subprocess.run(
        ["git", "commit", "--message", "next"],
        cwd=project,
        env=git_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert commit.returncode == 1


def test_keeps_an_existing_github_repository(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    remote = github_repository(git_env)
    run(["git", "init", "--quiet", "--bare", str(remote)], tmp_path, git_env)
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert "it exists already" in result.stdout
    assert [call.split("|")[1] for call in gh_calls(git_env)] == [
        f"repo view {REPOSITORY}"
    ]
    head = run(["git", "rev-parse", "HEAD"], project, git_env)
    assert run(["git", "rev-parse", "main"], remote, git_env) == head


def test_without_a_credential_fails_loudly_and_reruns(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    run(
        ["git", "config", "--global", "--unset", "credential.helper"], tmp_path, git_env
    )
    result = setup_git(project, git_env)
    assert result.returncode == 1
    assert "git has no GitHub credential" in result.stderr
    assert "sign in to GitHub in VS Code" in result.stderr
    assert gh_calls(git_env) == []
    # The local steps landed: once signed in, a rerun finishes the job.
    assert run(["git", "log", "--format=%s"], project, git_env) == "Initial commit"
    helper = str(tmp_path / "bin/credential-helper")
    run(["git", "config", "--global", "credential.helper", helper], tmp_path, git_env)
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert github_repository(git_env).exists()


def test_a_refused_creation_fails_loudly(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    result = setup_git(project, {**git_env, "FAKE_GH_REFUSE": "1"})
    assert result.returncode == 1
    assert "HTTP 403" in result.stderr  # gh's own error, then the fix
    assert f"could not create {REPOSITORY} on GitHub" in result.stderr
    assert "https://github.com/new" in result.stderr
    assert local_config(project, git_env, "branch.main.remote") == ""


def test_without_gh_fails_loudly(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    # A PATH with what the script needs except gh.
    tools = tmp_path / "tools"
    tools.mkdir()
    for tool in ["git", "sed", "dirname", "basename", "cut"]:
        found = shutil.which(tool)
        assert found, tool
        (tools / tool).symlink_to(found)
    result = setup_git(project, {**git_env, "PATH": str(tools)})
    assert result.returncode == 1
    assert "gh not on PATH - run this script from the dev container" in result.stderr


def test_refuses_a_project_inside_another_repository(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    project = copy_of(rendered, tmp_path)
    run(["git", "init"], tmp_path, git_env)
    parent_config = (tmp_path / ".git/config").read_text()
    result = setup_git(project, git_env)
    assert result.returncode == 1
    assert "is inside the git repository" in result.stderr
    assert not (project / ".git").exists()
    assert (tmp_path / ".git/config").read_text() == parent_config


def test_answers_reach_git_verbatim(
    rendered: Rendered, tmp_path: Path, git_env: dict[str, str]
) -> None:
    # is_email lets shell syntax through: quoted, it must stay inert text.
    # `$`, `{}`, `'` and backticks are all legal before the @-sign.
    email = "o'brien$HOME`touch${IFS}pwned`@example.com"
    description = "It's $(touch pwned) `touch pwned`"
    project = copy_of(
        rendered,
        tmp_path,
        f"target_email={email}",
        f"project_description={description}",
    )
    result = setup_git(project, git_env)
    assert result.returncode == 0, result.stderr
    assert local_config(project, git_env, "user.email") == email
    assert gh_calls(git_env)[1].endswith(f"--description {description}")
    assert not (project / "pwned").exists()
