"""Read a Dockerfile's stages - shared by the template and repo tests."""

import re

STAGE = re.compile(r"^FROM \S+ AS (\S+)$", re.MULTILINE)
UV_COPY = re.compile(r"^COPY --from=uv .*$", re.MULTILINE)
# How a stage runs uv without shipping it - see docs/architecture/cli-image.md.
UV_MOUNT = "--mount=from=uv,source=/uv,target=/bin/uv"


def stages(dockerfile: str) -> dict[str, str]:
    """
    Each named stage's instructions, after its FROM line.

    Args:
        dockerfile: The Dockerfile's text.

    Returns:
        The text of each stage, by the name its `FROM ... AS` line gives it.
    """
    parts = STAGE.split(dockerfile)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def uv_copies(dockerfile: str) -> dict[str, list[str]]:
    """
    The `COPY --from=uv` lines of each stage that has any.

    Args:
        dockerfile: The Dockerfile's text.

    Returns:
        The lines, by stage name. A stage that copies no uv binary is left out.
    """
    copies = {name: UV_COPY.findall(text) for name, text in stages(dockerfile).items()}
    return {name: lines for name, lines in copies.items() if lines}
