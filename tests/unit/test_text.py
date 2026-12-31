"""Unit tests for reflow_text - the wrapping of prose that holds answers."""

import re

import pytest

from firstkeel_kit.text import LINE_LENGTH, display_width, reflow_text

PROSE = (
    "Each database comes with a small connection module in `src/my_package/` "
    "and a test that connects for real. Run a module - `uv run python -m "
    "my_package.sqlite_db` - to log the database version, as of 2026. Step 1. "
    "it runs + checks > all # and ## of them | quickly = fine, too."
)


@pytest.mark.parametrize("prefix", ["", "# ", "    # "])
# From 30: room for the longest word plus a marker, even with the prefix.
@pytest.mark.parametrize("width", range(30, LINE_LENGTH + 1, 7))
def test_lines_fit_and_keep_every_word(width: int, prefix: str) -> None:
    lines = reflow_text(PROSE, width, prefix).splitlines()
    # Only a lone code span, which can't be broken, may overflow - with the
    # marker after it.
    assert all(
        len(line) <= width or line.removeprefix(prefix).count("`") == 2
        for line in lines
    )
    assert all(line.startswith(prefix) for line in lines)
    # A number that starts a line has its `.` escaped: the same word, rendered.
    words = " ".join(line.removeprefix(prefix) for line in lines).split()
    assert [word.replace("\\.", ".") for word in words] == PROSE.split()


@pytest.mark.parametrize("width", range(30, LINE_LENGTH + 1))
def test_no_line_starts_a_markdown_block(width: int) -> None:
    # A line starting `- `, `+ `, `> `, `# `, `## `, `| `, `= ` or a bare
    # `2026. ` would turn the prose into a list, quote, heading, table or
    # underline - for one of the linters, at least.
    lines = reflow_text(PROSE, width).splitlines()
    first_words = [line.split()[0] for line in lines[1:]]
    assert not set(first_words) & {"-", "+", ">", "#", "##", "|", "="}
    assert not [word for word in first_words if re.fullmatch(r"\d+[.)]", word)]


@pytest.mark.parametrize("marker", ["##", "######"])
def test_a_heading_marker_takes_the_word_before_it_along(marker: str) -> None:
    assert reflow_text(f"aaaa bbbb {marker}", 9) == f"aaaa\nbbbb {marker}"


def test_seven_hashes_may_start_a_line() -> None:
    # No heading has more than six, and rumdl's reflow breaks before them.
    assert reflow_text("aaaa bbbb #######", 9) == "aaaa bbbb\n#######"


@pytest.mark.parametrize("number", ["1.", "1)", "01.", "6.", "10.", "2026."])
def test_a_number_that_starts_a_line_is_escaped(number: str) -> None:
    # rumdl breaks before any number but 1, and leaves its line overlong rather
    # than break before 1; prettier joins a line that starts with any number.
    # Escaped, it renders the same, and both break before it.
    escaped = number[:-1] + "\\" + number[-1]
    assert reflow_text(f"aaaa bbbb {number}", 9) == f"aaaa bbbb\n{escaped}"


def test_a_number_inside_a_line_is_left_alone() -> None:
    assert reflow_text("aaaa 6. bbbb", 20) == "aaaa 6. bbbb"


def test_a_number_taken_along_by_a_marker_is_escaped() -> None:
    assert reflow_text("aaaa 6. -", 7) == "aaaa\n6\\. -"


def test_takes_runs_of_markers_along() -> None:
    assert reflow_text("aaaa bbbb - - cccc", 11) == "aaaa\nbbbb - -\ncccc"


def test_marker_after_a_lone_word_overflows_its_line() -> None:
    # Nothing to take along: a long line fails lint, a list item renders quietly.
    assert reflow_text("aaaaaaaaaa - b", 10) == "aaaaaaaaaa -\nb"


def test_marker_after_a_lone_code_span_overflows_its_line() -> None:
    assert reflow_text("run `a b c d` - now", 8) == "run\n`a b c d` -\nnow"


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


@pytest.mark.parametrize("width", range(30, LINE_LENGTH + 1))
def test_never_breaks_inside_a_code_span(width: int) -> None:
    lines = reflow_text(PROSE, width).splitlines()
    assert all(line.count("`") % 2 == 0 for line in lines)


def test_code_span_too_long_for_the_room_gets_its_own_line() -> None:
    assert reflow_text("run `a b c d` now", 8) == "run\n`a b c d`\nnow"


def test_keeps_punctuation_on_a_code_span() -> None:
    assert reflow_text("see (`a b`), then", 6) == "see\n(`a b`),\nthen"


def test_collapses_template_line_breaks_inside_a_code_span() -> None:
    assert reflow_text("run `uv run\n    pytest` now") == "run `uv run pytest` now"


def test_double_backticks_hold_a_single_one() -> None:
    assert reflow_text("x ``a ` b`` y", 4) == "x\n``a ` b``\ny"


def test_unmatched_backtick_is_a_plain_character() -> None:
    assert reflow_text("a ` b c", 3) == "a `\nb c"


def test_keeps_a_link_whole() -> None:
    # rumdl never breaks inside a link, so its normalize mode would rejoin one.
    assert reflow_text("see [the long link](#anchor) now", 12) == (
        "see\n[the long link](#anchor)\nnow"
    )


@pytest.mark.parametrize("stars", ["*", "**"])
def test_keeps_emphasis_whole(stars: str) -> None:
    emphasis = f"{stars}two words{stars}"
    assert reflow_text(f"a {emphasis} b", 8) == f"a\n{emphasis}\nb"


def test_lone_asterisks_are_plain_characters() -> None:
    # Each is a word of its own - and a marker, so no line starts with one.
    assert reflow_text("a * b * c", 5) == "a *\nb * c"


def test_first_prefix_hangs_over_the_continuation_lines() -> None:
    assert reflow_text("aaaa bbbb cccc dddd", 12, "   ", "1. ") == (
        "1. aaaa bbbb\n   cccc dddd"
    )


def test_first_prefix_counts_towards_the_first_line() -> None:
    assert reflow_text("aaaa bbbb cccc", 12, "", "10. ") == "10. aaaa\nbbbb cccc"


def test_escaped_asterisks_are_plain_characters() -> None:
    # markdown_text's escapes: `\*a b\*` is text, not emphasis to keep whole.
    assert reflow_text(r"\*a b\*", 4) == "\\*a\nb\\*"


@pytest.mark.parametrize(
    ("value", "width"),
    [
        ("abc", 3),
        ("", 0),
        ("亁亁", 4),
        ("\U0001f680", 2),
        ("Cafe\u0301", 4),
        # A spacing mark takes a column, as in rumdl - wcwidth counts none.
        ("b\uaaee", 2),
        ("\u0915\u093e", 2),
        # Unless it extends a grapheme, like Bengali's vowel sign AA.
        ("\u0995\u09be", 1),
        # A Prepend character joins the next one, in no column of its own.
        ("\u0d4e\u0d15", 1),
    ],
)
def test_display_width_counts_columns(value: str, width: int) -> None:
    assert display_width(value) == width


def test_display_width_names_a_control_character() -> None:
    with pytest.raises(ValueError, match="control character"):
        display_width("a\x07")


def test_wide_characters_count_two_columns() -> None:
    # Four code points but eight columns, as rumdl measures the line.
    assert reflow_text("亁亁 亁亁", 8) == "亁亁\n亁亁"
    assert reflow_text("亁亁 亁", 7) == "亁亁 亁"


def test_spacing_marks_count_a_column() -> None:
    # Two columns, not one: rumdl flagged the line wcwidth's count let through.
    assert reflow_text("b\uaaee c", 3) == "b\uaaee\nc"
    assert reflow_text("b\u09be c", 3) == "b\u09be c"
