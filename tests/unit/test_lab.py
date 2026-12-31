"""The names the labs give what they create."""

import re

import pytest

from firstkeel_kit.lab import lab_name
from firstkeel_kit.validation import REPO_NAME_MAX_LENGTH, is_repo_name

DNS_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?")


@pytest.mark.parametrize(
    ("repo_name", "expected"),
    [
        ("sample-project", "sample-project-lab"),
        # Neither a namespace nor a compose project takes `.` or `_`.
        ("my.repo_x", "my-repo-x-lab"),
        ("a--b", "a-b-lab"),
    ],
)
def test_a_lab_is_named_after_its_repository(repo_name: str, expected: str) -> None:
    assert lab_name(repo_name) == expected


def test_the_longest_repository_name_still_names_a_node() -> None:
    # kind's node is `<cluster>-control-plane`: a hostname, one DNS label.
    longest = "a" * 44 + "." + "b" * (REPO_NAME_MAX_LENGTH - 45)
    assert is_repo_name(longest)
    name = lab_name(longest)
    assert DNS_LABEL.fullmatch(name)
    assert DNS_LABEL.fullmatch(f"{name}-control-plane")
    assert len(f"{name}-control-plane") <= 63
    # A cut that lands on a separator leaves no `--`.
    assert "--" not in name
    assert name == "a" * 44 + "-lab"


def test_a_name_without_letters_or_digits_is_refused() -> None:
    with pytest.raises(ValueError, match="no letter or digit"):
        lab_name("._-")
