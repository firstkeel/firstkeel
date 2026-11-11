"""Unit tests for reflow_text - the wrapping of prose that holds answers."""

import pytest

from blueprint_kit.text import LINE_LENGTH, reflow_text

PROSE = (
    "Each database comes with a small connection module in `src/my_package/` "
    "and a test that connects for real. Run a module - `uv run python -m "
    "my_package.sqlite_db` - to log the database version, as of 2026. it runs "
    "+ checks > all # of them | quickly = fine, too."
)


@pytest.mark.parametrize("prefix", ["", "# ", "    # "])
# From 30: room for the longest word plus a marker, even with the prefix.
@pytest.mark.parametrize("width", range(30, LINE_LENGTH + 1, 7))
def test_lines_fit_and_keep_every_word(width: int, prefix: str) -> None:
    lines = reflow_text(PROSE, width, prefix).splitlines()
    assert all(len(line) <= width for line in lines)
    assert all(line.startswith(prefix) for line in lines)
    assert " ".join(line.removeprefix(prefix) for line in lines).split() == (
        PROSE.split()
    )


@pytest.mark.parametrize("width", range(30, LINE_LENGTH + 1))
def test_no_line_starts_a_markdown_block(width: int) -> None:
    # A line starting `- `, `+ `, `> `, `# `, `| `, `2026. ` or `= ` would
    # turn the prose into a list, quote, heading, table or underline.
    lines = reflow_text(PROSE, width).splitlines()
    first_words = [line.split()[0] for line in lines[1:]]
    assert not set(first_words) & {"-", "+", ">", "#", "|", "2026.", "="}


def test_takes_runs_of_markers_along() -> None:
    assert reflow_text("aaaa bbbb - - cccc", 11) == "aaaa\nbbbb - -\ncccc"


def test_marker_after_a_lone_word_stays() -> None:
    # Nothing to take along: the only other way out would be a longer line.
    assert reflow_text("aaaaaaaaaa - b", 10) == "aaaaaaaaaa\n- b"


def test_keeps_a_word_longer_than_the_width_whole() -> None:
    # rumdl and ruff let a line overflow by one word without spaces.
    long_word = "x" * 30
    assert reflow_text(f"see {long_word} now", 20) == f"see\n{long_word}\nnow"


def test_collapses_whitespace_and_template_line_breaks() -> None:
    assert reflow_text("\n  one\n two   three \n") == "one two three"


def test_empty_text_renders_nothing() -> None:
    assert reflow_text(" \n ") == ""


def test_defaults_to_the_generated_line_length() -> None:
    line = reflow_text("word " * 100).splitlines()[0]
    assert len(line) <= LINE_LENGTH < len(line) + len(" word")
