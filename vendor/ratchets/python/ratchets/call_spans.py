"""THE CALLS A COVERAGE STATEMENT SITS IN (the uncovered gate's `uncovered-ignored-calls`): which source spans are a call
`<receiver>.<name>(...)` with <name> among given method names, so a statement inside a logger call is not held against a file.

scoverage's XML names a statement by `start`/`end` offsets into its source and by no symbol, so the call is found in the source text.
The offsets count UTF-16 code units of the decoded text (scalac positions index its char array): `utf16_units` turns every character
outside the Basic Multilingual Plane into two, so an offset indexes the text one-to-one. The lexer skips comments, character
literals and strings (triple-quoted, interpolated with `${...}` holding code) so a paren in them never counts.

A call is a receiver chain of identifiers (`logger`, `this.logger`, `a.b.c`), a dot, the name, then `(`: `warn(` with no receiver, a
method called `warning` or `errorCount`, and a receiver that is itself a call (`logger().warn(`) are no call of the set. A span is
inside when it lies wholly in `[receiver start, closing paren]`: the call's own statement and its arguments' statements, never one
that begins before the receiver or ends after the closing paren."""
from __future__ import annotations

import re
from typing import FrozenSet, List, Sequence, Tuple

Span = Tuple[int, int]
ASTRAL = re.compile("[\U00010000-\U0010ffff]")
IDENTIFIER_PART = re.compile(r"[\w$]")
BACKWARDS_WINDOW = 400   # how far before a `(` the receiver chain and the name are looked for


def utf16_units(text: str) -> str:
    """`text` with each character outside the BMP made two (a filler pair), so a UTF-16 offset is a string index."""
    return ASTRAL.sub("\ufffd\ufffd", text)


def skip_comment(text: str, i: int) -> int:
    """The index after the comment starting at `i` (`//` to the line end, `/* */` nested)."""
    if text.startswith("//", i):
        end = text.find("\n", i)
        return len(text) if end < 0 else end
    depth, i = 1, i + 2
    while i < len(text) and depth:
        if text.startswith("/*", i):
            depth, i = depth + 1, i + 2
        elif text.startswith("*/", i):
            depth, i = depth - 1, i + 2
        else:
            i += 1
    return i


def skip_char(text: str, i: int) -> int:
    """The index after the character literal at `i` (`'a'`, `'\\n'`, `'('`); `i + 1` for a quote that starts no literal (a symbol)."""
    if text.startswith("\\", i + 1):
        end = text.find("'", i + 3)
        return i + 1 if end < 0 else end + 1
    return i + 3 if text.startswith("'", i + 2) else i + 1


def skip_braces(text: str, i: int) -> int:
    """The index after the `}` closing the `{` at `i` (code: strings, comments and characters inside are skipped)."""
    depth = 0
    while i < len(text):
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i = skip_literal(text, i)
    return i


def skip_literal(text: str, i: int) -> int:
    """The index after the string, comment or character literal at `i`, else `i + 1`."""
    c = text[i]
    if c == '"':
        return skip_string(text, i)
    if c == "'":
        return skip_char(text, i)
    return skip_comment(text, i) if c == "/" and text.startswith(("//", "/*"), i) else i + 1


def skip_string(text: str, i: int) -> int:
    """The index after the string whose opening quote is at `i` (interpolated when an identifier precedes it)."""
    interpolated = i > 0 and IDENTIFIER_PART.match(text[i - 1]) is not None
    return skip_triple(text, i + 3, interpolated) if text.startswith('"""', i) else skip_single(text, i + 1, interpolated)


def skip_interpolation(text: str, i: int) -> int:
    """The index after the `$$` or `${...}` of an interpolated string at `i`, else `i + 1`."""
    if text.startswith("$$", i):
        return i + 2
    return skip_braces(text, i + 1) if text.startswith("${", i) else i + 1


def skip_single(text: str, i: int, interpolated: bool) -> int:
    """The index after a one-line string whose content starts at `i`."""
    while i < len(text):
        if text[i] == '"':
            return i + 1
        i = i + 2 if text[i] == "\\" else skip_interpolation(text, i) if interpolated else i + 1
    return i


def skip_triple(text: str, i: int, interpolated: bool) -> int:
    """The index after a triple-quoted string whose content starts at `i` (quotes beyond the closing three belong to it)."""
    while i < len(text):
        if text.startswith('"""', i):
            i += 3
            while text.startswith('"', i):
                i += 1
            return i
        i = skip_interpolation(text, i) if interpolated else i + 1
    return i


def paren_pairs(text: str) -> List[Span]:
    """Every `(`..`)` of the code as (open index, close index), strings, comments and characters left out."""
    pairs: List[Span] = []
    opened: List[int] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "(":
            opened.append(i)
        elif c == ")" and opened:
            pairs.append((opened.pop(), i))
        i = skip_literal(text, i)
    return pairs


def receiver_start(text: str, opening: int, names: FrozenSet[str]) -> int:
    """Where the chain `a.b.<name>` ends at the `(` at `opening` begins, -1 when no such chain with <name> in `names` does."""
    before = text[max(0, opening - BACKWARDS_WINDOW):opening]
    found = re.search(r"((?:[A-Za-z_$][\w$]*\s*\.\s*)+)([A-Za-z_$][\w$]*)\s*$", before)
    if found is None or found.group(2) not in names:
        return -1
    return opening - len(before) + found.start()


def call_spans(text: str, names: FrozenSet[str]) -> List[Span]:
    """The spans `[receiver start, closing paren + 1)` of the calls `<receiver>.<name>(...)` with <name> in `names`; `text` through `utf16_units`."""
    starts = ((receiver_start(text, opening, names), closing) for opening, closing in paren_pairs(text))
    return [(start, closing + 1) for start, closing in starts if start >= 0]


def inside(span: Span, calls: Sequence[Span]) -> bool:
    """`span` (start, end exclusive) lies wholly in one of `calls`."""
    return any(start <= span[0] and span[1] <= end for start, end in calls)
