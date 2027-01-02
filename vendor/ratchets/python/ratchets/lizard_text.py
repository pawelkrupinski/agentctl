"""THE TEXT LIZARD IS GIVEN for a Swift or Kotlin file: the source, changed only where lizard's reader (1.26.1) would read
something else than what is written. Pure: lizard's own tokens in, the text out, every line kept.

- Kotlin `->` outside a `when` body (a lambda's parameters, a function type) is blanked. lizard takes it for the start of an
  anonymous function whose body is the next `{` or `=` anywhere below: it swallows the functions in between, into one
  `(anonymous)` of any length, or into none.
- The receiver of a Kotlin extension function (`fun List<T>.second()`) is blanked: lizard gives up on the function at the `.`, so
  no extension function was measured. Its rows are keyed by the function's own name.
- A backticked Kotlin function name of several words gets `_` for what is no letter or digit: lizard reads one word between
  backticks, and measured no such function.
- A Kotlin `import` line is blanked: an imported name `get` or `set` read as a property accessor, a function as long as what
  follows it.
- A `{` or `}` straight after a `,` (a closure as a later argument, a trailing comma), and in Kotlin a `when` or a `->` there,
  gets a `_` before it. lizard reads the token after a `,` as a declared name and drops it: a lost brace ends the enclosing
  function early, a lost `when` turns its arrows into the case above."""
from __future__ import annotations

import re
from typing import List, Sequence, Set

COMMENT = ("//", "/*")
EATEN = {"swift": ("{", "}"), "kotlin": ("{", "}", "when", "->")}
WHEN_HEAD, WHEN_BODY, OTHER = "when (", "when {", "other"
HEADER_END = ("(", "{", "=", "`", "fun")   # where a `fun`'s receiver can no longer follow
BACKTICKED = re.compile(r"(\bfun\b[^`\n({=]*)`([^`\n]+)`")


class Brackets:
    """The open brackets of a Kotlin file, read token by token: which `->` is a `when` body's own."""

    def __init__(self) -> None:
        self.open: List[str] = []
        self.awaiting_body = False   # `when` read, with its subject if any, and its `{` not yet
        self.previous = ""

    def read(self, token: str) -> None:
        awaiting, self.awaiting_body = self.awaiting_body, False
        if token == "when":
            self.awaiting_body = self.previous not in (".", "::")
        elif token == "(":
            self.open.append(WHEN_HEAD if awaiting else OTHER)
        elif token == "{":
            self.open.append(WHEN_BODY if awaiting else OTHER)
        elif token in (")", "}") and self.open:
            self.awaiting_body = self.open.pop() == WHEN_HEAD
        self.previous = token

    def in_when_body(self) -> bool:
        return bool(self.open) and self.open[-1] == WHEN_BODY


def receiver_end(tokens: Sequence[str], start: int) -> int:
    """The index of the `.` closing the receiver of the `fun` whose header starts at `start`; -1 when it has none."""
    depth, last = 0, -1
    for at in range(start, len(tokens)):
        token = tokens[at]
        if depth == 0 and token in HEADER_END:
            break
        if depth == 0 and token in (".", "?."):
            last = at
        elif token != "->":
            depth += token.count("<") - token.count(">")
    return last


def receivers(tokens: Sequence[str]) -> Set[int]:
    """The indices of the tokens that are part of an extension function's receiver, newlines and comments apart."""
    out: Set[int] = set()
    for at, token in enumerate(tokens):
        if token == "fun":
            out.update(inside for inside in range(at + 1, receiver_end(tokens, at + 1) + 1)
                       if tokens[inside] != "\n" and not tokens[inside].startswith(COMMENT))
    return out


def imports(tokens: Sequence[str]) -> Set[int]:
    """The indices of each Kotlin `import` line's tokens, its newline apart."""
    out: Set[int] = set()
    inside = False
    for at, token in enumerate(tokens):
        inside = token != "\n" and (inside or token == "import")
        if inside:
            out.add(at)
    return out


def blanked(language: str, tokens: Sequence[str]) -> Set[int]:
    """The indices of the tokens lizard is to read as spaces, whatever stands around them."""
    return receivers(tokens) | imports(tokens) if language == "kotlin" else set()


def changed(language: str, tokens: Sequence[str]) -> str:
    """The tokens joined, with the arrows blanked and the names to drop put in."""
    brackets, gone = Brackets(), blanked(language, tokens)
    out: List[str] = []
    previous = ""
    for at, token in enumerate(tokens):
        if at in gone:
            out.append(" " * len(token))
        elif token.isspace() or token.startswith(COMMENT):
            out.append(token)
        else:
            out.append(shown(language, token, previous, brackets))
            brackets.read(token)
            previous = token
    return "".join(out)


def shown(language: str, token: str, previous: str, brackets: Brackets) -> str:
    """One significant token as lizard is to read it."""
    if language == "kotlin" and token == "->" and not brackets.in_when_body():
        return "  "
    return f"_ {token}" if previous == "," and token in EATEN[language] else token


def one_word(found: "re.Match[str]") -> str:
    return found.group(1) + "`" + re.sub(r"\W", "_", found.group(2)) + "`"


def readable(language: str, tokens: Sequence[str]) -> str:
    """The file's text for lizard, from lizard's tokens of it (`language`: swift or kotlin)."""
    text = changed(language, tokens)
    return BACKTICKED.sub(one_word, text) if language == "kotlin" else text
