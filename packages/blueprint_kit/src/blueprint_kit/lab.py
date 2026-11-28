# The names the labs give what they create - see
# docs/architecture/observability.md.

import re
from typing import Final

LAB_SUFFIX: Final = "-lab"
# What lab/.env.example sets by default, on 127.0.0.1: not the devcontainer's
# forwarded 3000 and 8000, so a lab and the devcontainer can run side by side.
GRAFANA_PORT: Final = 3300
API_PORT: Final = 8300
# kind names its node container `<cluster>-control-plane`, which becomes the
# node's hostname: a DNS label of at most 63 characters.
_NODE_SUFFIX: Final = "-control-plane"
_DNS_LABEL_MAX: Final = 63
_NOT_DNS: Final = re.compile(r"[^a-z0-9]+")


def lab_name(repo_name: str) -> str:
    """
    Name a project's lab: its compose project, kind cluster and namespace.

    A repository name may hold `.` and `_` and run to 100 characters; a
    Kubernetes namespace, a kind cluster's node and a compose project take
    neither. So every other run of characters becomes one `-`, and the name is
    cut where `<name>-control-plane` still fits a DNS label.

    Args:
        repo_name: The `repo_name` answer - lowercase letters and digits,
            joined by single `.`, `_` or `-`.

    Returns:
        str: `<repo>-lab`, a DNS label: `my.repo_x` gives `my-repo-x-lab`.

    Raises:
        ValueError: If nothing of the name is a letter or digit.
    """
    base = _NOT_DNS.sub("-", repo_name.lower()).strip("-")
    if not base:
        raise ValueError(f"{repo_name!r} has no letter or digit to name a lab after")
    room = _DNS_LABEL_MAX - len(LAB_SUFFIX) - len(_NODE_SUFFIX)
    return base[:room].rstrip("-") + LAB_SUFFIX
