import re

# The generated project's line length: ruff's default, and rumdl's in its
# pyproject.toml.
LINE_LENGTH = 88

# A word that would turn the line it starts into a list item, quote, heading,
# table row or setext underline - so a break must not land before it.
_BLOCK_MARKER = re.compile(r"[-+*>#|]|\d+[.)]|=+|-+")


def reflow_text(text: str, width: int = LINE_LENGTH, prefix: str = "") -> str:
    """
    Rewrap prose holding answers so no line outgrows the width.

    A template can't wrap a sentence by hand once an answer of unknown length
    sits inside it: the right breaks change with the answer. The prefix - an
    indent, or `# ` for a comment - starts every line and counts towards the
    width. Whitespace collapses, so the text must be a single paragraph. A word
    longer than the room left stays whole on its own line, which the linters
    allow.
    """
    room = width - len(prefix)
    lines: list[list[str]] = []
    for word in text.split():
        if lines and len(" ".join([*lines[-1], word])) <= room:
            lines[-1].append(word)
        else:
            line = [word]
            # Take earlier words along until a non-marker starts the line.
            while lines and len(lines[-1]) > 1 and _BLOCK_MARKER.fullmatch(line[0]):
                line.insert(0, lines[-1].pop())
            lines.append(line)
    return "\n".join(prefix + " ".join(line) for line in lines)
