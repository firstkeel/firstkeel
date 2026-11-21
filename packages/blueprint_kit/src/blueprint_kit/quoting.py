"""
Write an answer into a file format as text that reads back unchanged.

Each format a free-text answer lands in has its own escaping: `tojson` for JSON,
`shell_quote` for a shell word, and these for Markdown, Python and TOML. Escaping
makes the answer data - whatever it holds, it can't end its string, open a
code span or start a heading.
"""

import re

# Markdown punctuation that starts inline markup anywhere in a line: code spans,
# emphasis, links, inline HTML, headings, table cells, strikethrough and code
# fences, GitHub's math, and @-mentions and email autolinks. CommonMark lets a
# backslash escape any ASCII punctuation, and rumdl reads the escaped text as the
# literal character - except a footnote: its MD066 still reads `\[^x` as one,
# so the `^` is escaped too.
_INLINE_MARKUP = re.compile(
    r"[\\`*_\[\]<>#|~$@^]"
    # A character reference: `&copy;` or `&#169;` would render as a symbol.
    r"|&(?=#?\w+;)"
    # A bare URL, which GitHub links and rumdl's MD034 rejects.
    r"|:(?=//)"
    r"|(?<=\b[Ww][Ww][Ww])\.",
)
# A block marker that only counts at a line's start: a list item or a setext
# underline (`#`, `>` and `|` are escaped anywhere). reflow_text never breaks a
# line before one, but the text's first word starts its line whatever it is.
_LEADING_MARKER = re.compile(r"\s*(?:[-+=]|\d+[.)])")


def markdown_text(text: str) -> str:
    """
    Escape plain text for Markdown, so it renders as written.

    Returns:
        str: The text with each character that would start markup backslash-
            escaped - unchanged when it has none.
    """
    escaped = _INLINE_MARKUP.sub(lambda match: "\\" + match[0], text)
    marker = _LEADING_MARKER.match(escaped)
    if marker is None:
        return escaped
    # The marker's last character: `-`, or the `.` of `1.`.
    end = marker.end() - 1
    return escaped[:end] + "\\" + escaped[end:]


_SINGLE, _DOUBLE = "'", '"'


def _escape(char: str, quote: str) -> str:
    if char in ("\\", quote):
        return "\\" + char
    if " " <= char <= "~":
        return char
    # Everything else is escaped, not only control characters: ruff's RUF001
    # flags a no-break space, an en dash or a Cyrillic letter in a Latin word
    # as a lookalike, and can't tell one typed on purpose from a homoglyph.
    code = ord(char)
    return f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"


def python_string(text: str) -> str:
    """
    Write text as a Python string literal, already in ruff's format.

    `tojson` gives a valid literal too, but always double-quoted - and ruff
    format switches to single quotes when that needs fewer escapes, so the
    generated project would fail its own `ruff format --check`.

    Returns:
        str: A quoted literal that evaluates to the text, ASCII only.
    """
    quote = _SINGLE if text.count(_DOUBLE) > text.count(_SINGLE) else _DOUBLE
    return quote + "".join(_escape(char, quote) for char in text) + quote


def python_text(text: str) -> str:
    """
    Escape text for inside a double-quoted Python string, triple-quoted too.

    For an answer inside a longer literal, such as a marimo cell's Markdown.
    Ruff format never touches a string's contents, so the line stays put
    however long the escapes make it - where a literal of its own would be
    wrapped in parentheses once it outgrew the line.

    Returns:
        str: The text with backslashes, double quotes and every non-ASCII
            character escaped - it can't end the string, whatever it holds.
    """
    return "".join(_escape(char, _DOUBLE) for char in text)


def _toml_escape(char: str) -> str:
    if char in ("\\", _DOUBLE):
        return "\\" + char
    code = ord(char)
    if 0xD800 <= code <= 0xDFFF:
        # UTF-8 can't encode one, and TOML has no escape for one.
        raise ValueError(
            f"lone surrogate U+{code:04X} can't be written to TOML - the answer "
            "came from undecodable bytes; retype it as text."
        )
    if code < 0x20 or code == 0x7F:
        return f"\\u{code:04x}"
    return char


def toml_string(text: str) -> str:
    """
    Write text as a TOML basic string.

    Not `tojson`: JSON writes a character beyond U+FFFF as a surrogate pair of
    escapes, which TOML rejects - an emoji in the answer would leave
    pyproject.toml unreadable. TOML takes any other character as it is.

    Returns:
        str: A double-quoted string that TOML reads back as the text.

    Raises:
        ValueError: If the text holds a lone surrogate - naming it.
    """
    return _DOUBLE + "".join(_toml_escape(char) for char in text) + _DOUBLE
