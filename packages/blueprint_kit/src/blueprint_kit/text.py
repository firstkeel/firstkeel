import re

# The generated project's line length: ruff's default, and rumdl's in its
# pyproject.toml.
LINE_LENGTH = 88

# A word that would turn the line it starts into a list item, quote, heading,
# table row or setext underline - so a break must not land before it.
_BLOCK_MARKER = re.compile(r"[-+*>#|]|\d+[.)]|=+|-+")

# A word, with any code span in it taken whole - spaces included - so a
# command quoted in prose stays on one line and can be copied from the source.
# A span closes on a backtick run as long as the one that opened it, as in
# CommonMark. An unmatched backtick is a plain character.
_WORD = re.compile(r"(?:[^\s`]|(`+)[^`].*?(?<!`)\1(?!`))+|\S+", re.DOTALL)


def reflow_text(text: str, width: int = LINE_LENGTH, prefix: str = "") -> str:
    """
    Rewrap prose holding answers so no line outgrows the width.

    A template can't wrap a sentence by hand once an answer of unknown length
    sits inside it: the right breaks change with the answer. The prefix - an
    indent, or `# ` for a comment - starts every line and counts towards the
    width. Whitespace collapses, so the text must be a single paragraph. A word
    longer than the room left stays whole on its own line, which the linters
    allow. A code span counts as one word, so the same holds for it - but a
    linter flags an overlong span with spaces in it, so keep quoted commands
    short.
    """
    room = width - len(prefix)
    lines: list[list[str]] = []
    for match in _WORD.finditer(text):
        word = " ".join(match[0].split())
        if lines and len(" ".join([*lines[-1], word])) <= room:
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
            lines.append(line)
    return "\n".join(prefix + " ".join(line) for line in lines)
