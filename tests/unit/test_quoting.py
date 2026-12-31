"""Unit tests for the filters that escape a free-text answer for its file format."""

import ast
import string
import tomllib

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from markdown_it import MarkdownIt

from firstkeel_kit.quoting import (
    markdown_text,
    python_string,
    python_text,
    toml_string,
)
from firstkeel_kit.text import reflow_text

# What the free-text questions accept - any printable text - heavy on the ASCII
# punctuation that means something in Markdown or Python.
PRINTABLE = st.text(
    st.characters(exclude_categories=("C", "Z"))
    | st.sampled_from(string.punctuation)
    | st.just(" ")
)
# GitHub's flavour, as far as it reads inline text: CommonMark plus
# strikethrough.
GFM = MarkdownIt("commonmark").enable("strikethrough")
TEXT_TOKENS = {"text", "text_special"}


@given(st.text())
@example('"""')
@example("'''")
@example("\\")
@example("x\\")
@example('It\'s "quoted"')
# An en dash, a no-break space and a Cyrillic a: lookalikes ruff flags.
@example("\u2013 \u00a0 \u0430 \U0001f680 \x00 \n")
def test_python_string_reads_back_unchanged(value: str) -> None:
    literal = python_string(value)
    assert ast.literal_eval(literal) == value
    # Nothing ruff's RUF001 could flag as a lookalike, nothing invisible.
    assert literal.isascii()
    assert literal.isprintable()


@given(st.text())
@example('"""')
@example('x"')
@example("x\\")
def test_python_text_reads_back_inside_any_double_quotes(value: str) -> None:
    escaped = python_text(value)
    assert escaped.isascii()
    for quotes in ('"', '"""'):
        assert ast.literal_eval(quotes + escaped + quotes) == value


def test_python_text_leaves_single_quotes_alone() -> None:
    assert python_text("Bob's") == "Bob's"


@pytest.mark.parametrize(
    ("value", "literal"),
    [
        ("plain", '"plain"'),
        ("it's", '"it\'s"'),
        ('a "b"', "'a \"b\"'"),
        # A tie keeps ruff's preferred double quotes.
        ("'\"", '"\'\\""'),
        ("a\\b", '"a\\\\b"'),
        ("é", '"\\u00e9"'),
        ("\U0001f680", '"\\U0001f680"'),
    ],
)
def test_python_string_quotes_as_ruff_format_does(value: str, literal: str) -> None:
    # Ruff prefers double quotes, unless single ones need fewer escapes.
    assert python_string(value) == literal


@given(PRINTABLE)
@example("<b>bold</b> *em* _em_ `code` [link](#x) ![img](y)")
@example("~~struck~~ ~~~ ``` $x$ | a | @mention")
@example("a footnote[^1] [^1]: and its definition")
@example("&copy; &#169; &#x41; &amp")
@example("trailing \\")
@example("a\\*b")
def test_markdown_text_renders_as_written(value: str) -> None:
    tokens = GFM.parseInline(markdown_text(value))[0].children or []
    assert {token.type for token in tokens} <= TEXT_TOKENS
    assert "".join(token.content for token in tokens) == value


@given(PRINTABLE, st.integers(min_value=10, max_value=88))
@example("+ starts a list", 88)
@example("12) starts one too", 88)
@example("  - after spaces", 88)
@example("a - b + c = d 1. e", 3)
@example("text\n===", 88)
def test_reflowed_markdown_text_is_one_plain_paragraph(value: str, width: int) -> None:
    # As README.md and AGENTS.md write a description: escaped, then wrapped.
    tokens = GFM.parse(reflow_text(markdown_text(value), width))
    if not value.split():
        assert tokens == []
        return
    assert [token.type for token in tokens] == [
        "paragraph_open",
        "inline",
        "paragraph_close",
    ]
    children = tokens[1].children or []
    assert {token.type for token in children} <= {*TEXT_TOKENS, "softbreak"}
    text = "".join(
        " " if token.type == "softbreak" else token.content for token in children
    )
    assert text.split() == value.split()


@pytest.mark.parametrize(
    "value",
    ["Paradox Specifier", "Bob's R&D (Café) v2.0 - A/B: Why?", "a 1. + - = !"],
)
def test_markdown_text_leaves_plain_text_alone(value: str) -> None:
    # A marker past the first word is reflow_text's job, not an escape.
    assert markdown_text(value) == value


@pytest.mark.parametrize(
    ("value", "escaped"),
    [
        ("- a", "\\- a"),
        ("+a", "\\+a"),
        ("=", "\\="),
        ("  12. a", "  12\\. a"),
        ("3) a", "3\\) a"),
        ("1.5 a", "1\\.5 a"),
        ("12 a", "12 a"),
    ],
)
def test_markdown_text_escapes_a_leading_block_marker(value: str, escaped: str) -> None:
    assert markdown_text(value) == escaped


@pytest.mark.parametrize(
    ("value", "escaped"),
    [
        ("https://x.io", "https\\://x.io"),
        ("see www.x.io", "see www\\.x.io"),
        ("WWW.X.IO", "WWW\\.X.IO"),
        # Not a bare URL: www is part of a longer word.
        ("awww.", "awww."),
        ("a@b.io", "a\\@b.io"),
        ("&copy;", "\\&copy;"),
        ("R&D", "R&D"),
    ],
)
def test_markdown_text_breaks_autolinks_and_references(
    value: str, escaped: str
) -> None:
    # GitHub would link a bare URL or email and rumdl's MD034 rejects one;
    # a character reference would render as its symbol.
    assert markdown_text(value) == escaped


@given(st.text())
@example('"\\')
@example("\U0001f680")
@example("\x00\x7f\t\n")
def test_toml_string_reads_back_unchanged(value: str) -> None:
    assert tomllib.loads(f"key = {toml_string(value)}")["key"] == value


def test_toml_string_keeps_text_as_typed() -> None:
    # Only what TOML requires is escaped: an emoji stays readable.
    assert toml_string('Café "\U0001f680"') == '"Café \\"\U0001f680\\""'


def test_toml_string_names_a_lone_surrogate() -> None:
    with pytest.raises(ValueError, match="lone surrogate U\\+D800"):
        toml_string("a\ud800")
