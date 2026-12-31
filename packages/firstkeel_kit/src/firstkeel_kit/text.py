import functools
import re
import unicodedata

from wcwidth import wcswidth
from wcwidth.bisearch import bisearch
from wcwidth.table_grapheme import GRAPHEME_EXTEND, GRAPHEME_PREPEND

# The generated project's line length: ruff's default, and rumdl's in its
# pyproject.toml.
LINE_LENGTH = 88


def display_width(text: str) -> int:
    """
    The columns text takes, as rumdl and ruff count a line's length.

    Not len(): a wide character - CJK, most emoji - takes two columns, and a
    combining mark none, so a line of either would wrap where the linters
    don't expect it.

    Returns:
        int: The width in columns.

    Raises:
        ValueError: If the text holds a control character, which has no width.
    """
    # Both linters measure with Rust's unicode-width, which wcwidth disagrees
    # with on two classes - checked against rumdl for every code point. A
    # spacing mark, like Meetei Mayek's `ꫮ`, takes a column of its own unless
    # it extends a grapheme: wcwidth widens its whole grapheme to two columns
    # instead, however many marks it holds. A Prepend character, which joins
    # the character after it, takes none. So wcwidth measures the rest, and
    # each spacing mark adds its column. Four characters unicode-width sizes
    # by their neighbours stay as wcwidth counts them: U+17A4, U+17D8, U+2D7F
    # and U+A8FA.
    width = wcswidth("".join(char for char in text if _column(char) is None))
    if width < 0:
        raise ValueError(
            f"{text!r} holds a control character, which has no display width - "
            "the questions' validators keep them out of every answer."
        )
    return width + sum(_column(char) or 0 for char in text)


@functools.cache
def _column(char: str) -> int | None:
    """
    The columns of a spacing mark or Prepend character, as the linters count.

    Returns:
        int | None: 1 for a spacing mark that doesn't extend a grapheme, 0 for
        one that does and for a Prepend character, None for any other
        character: wcwidth measures those.
    """
    if unicodedata.category(char) == "Mc":
        return 0 if bisearch(ord(char), GRAPHEME_EXTEND) else 1
    if bisearch(ord(char), GRAPHEME_PREPEND):
        return 0
    return None


# A word that would turn the line it starts into a list item, quote, heading,
# table row or setext underline - so a break must not land before it. A heading
# has at most six #: rumdl's reflow starts a line with `#######`.
_BLOCK_MARKER = re.compile(r"[-+*>|]|#{1,6}|=+|-+")
# A number that reads as a list item's at a line's start. The linters disagree
# on which do: rumdl follows CommonMark, where only a list numbered from 1
# interrupts a paragraph, so its reflow breaks before `6.` - and then won't
# break before `1.` at all, and leaves the line overlong. prettier takes every
# number for a list item, and joins the line back up. So a line the reflow
# starts with one escapes its `.` or `)`: `6\.` renders as `6.`, and both
# tools break before it.
_NUMBER_MARKER = re.compile(r"\d+[.)]")

# A word, with any code span, link or emphasis in it taken whole - spaces
# included. A command quoted in prose stays on one line and can be copied from
# the source, and the breaks match rumdl's, which never splits a link or an
# emphasis either. A code span closes on a backtick run as long as the one that
# opened it, as in CommonMark. An unmatched backtick or asterisk is a plain
# character, and so is a backslash-escaped one - as markdown_text writes an
# answer - so it never opens a span that runs past a space.
_WORD = re.compile(
    r"(?:\\\S"
    r"|(?P<ticks>`+)[^`].*?(?<!`)(?P=ticks)(?!`)"
    r"|\[[^\]]*\]\([^)\s]*\)"
    r"|(?P<stars>\*\*?)(?=[^\s*])[^*]+?(?<=[^\s*])(?P=stars)"
    r"|[^\s`])+"
    r"|\S+",
    re.DOTALL,
)


def reflow_text(
    text: str,
    width: int = LINE_LENGTH,
    prefix: str = "",
    first_prefix: str | None = None,
) -> str:
    """
    Rewrap prose holding answers so no line outgrows the width.

    A template can't wrap a sentence by hand once an answer of unknown length
    sits inside it: the right breaks change with the answer. The prefix - an
    indent, or `# ` for a comment - starts every line and counts towards the
    width. The first_prefix replaces it on the first line, so a list item's
    marker can hang over its indented continuation lines. Whitespace
    collapses, so the text must be a single paragraph. A word longer than the
    room left stays whole on its own line, which the linters allow. A code
    span, link or emphasis counts as one word, so the same holds for it - but
    a linter flags an overlong span with spaces in it, so keep quoted commands
    short. A number like `6.` that a break leaves at a line's start gets a
    backslash before its `.`: Markdown's escape, so a comment must not hold
    one.
    """
    first = prefix if first_prefix is None else first_prefix
    lines: list[list[str]] = []
    for match in _WORD.finditer(text):
        word = " ".join(match[0].split())
        room = width - display_width(first if len(lines) == 1 else prefix)
        if lines and display_width(" ".join([*lines[-1], word])) <= room:
            lines[-1].append(word)
        else:
            line = [word]
            # Take earlier words along until a non-marker starts the line. A
            # lone word can't give one up, so the line joins it and overflows:
            # the linters report that, a stray Markdown block renders silently.
            while lines and _BLOCK_MARKER.fullmatch(line[0]):
                if len(lines[-1]) == 1:
                    line = lines.pop() + line
                else:
                    line.insert(0, lines[-1].pop())
            if lines and _NUMBER_MARKER.fullmatch(line[0]):
                line[0] = line[0][:-1] + "\\" + line[0][-1]
            lines.append(line)
    return "\n".join(
        (first if index == 0 else prefix) + " ".join(line)
        for index, line in enumerate(lines)
    )
