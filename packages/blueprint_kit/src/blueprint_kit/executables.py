"""
The template's executables, named as a project renders them.

On a core.filemode=false checkout git adds every new file as 100644, so the
generated scripts/setup_git marks the project's executables as 100755 before
its first commit. executables.toml lists them by their path in the template;
blueprint_refresh.executables rewrites it from git's index
(scripts/update_executables), never copier.
"""

import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath
from typing import Final

from jinja2 import Environment, pass_context
from jinja2.runtime import Context

EXECUTABLES_FILE: Final = Path(__file__).with_name("executables.toml")
UPDATE_COMMAND: Final = "scripts/update_executables"
# Copier's default _templates_suffix; copier.yml keeps it.
TEMPLATES_SUFFIX: Final = ".jinja"


class ExecutablesError(Exception):
    """executables.toml doesn't hold what it should."""


def load_executables(path: Path = EXECUTABLES_FILE) -> list[str]:
    """
    Read the template's executables, by their path in the template.

    Raises:
        ExecutablesError: If the file has no `paths` list of strings.
    """
    paths = tomllib.loads(path.read_text(encoding="utf-8")).get("paths")
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise ExecutablesError(
            f"{path} has no `paths` list of strings - regenerate it with "
            f"{UPDATE_COMMAND}."
        )
    return paths


def rendered_paths(
    environment: Environment, variables: Mapping[str, object], paths: Iterable[str]
) -> list[str]:
    """
    Name each template path as copier renders it, and drop those it skips.

    Like copier: the suffix comes off first, then each part renders on its
    own, and a part that renders empty skips the file.
    """
    rendered = []
    for path in paths:
        parts = PurePosixPath(path.removesuffix(TEMPLATES_SUFFIX)).parts
        names = [environment.from_string(part).render(variables) for part in parts]
        if all(names):
            rendered.append("/".join(names))
    return rendered


@pass_context
def executable_paths(context: Context) -> list[str]:
    """
    The executables this render holds, by their path in the project.

    Args:
        context: The calling template's - Jinja passes it.
    """
    return rendered_paths(context.environment, context.get_all(), load_executables())
