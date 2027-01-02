"""THE SWIFT AND KOTLIN READER's tokens, as a tree: identifiers, literals and operators, each `()` `[]` `{}` one group holding
its own, so no front end counts brackets. Comments are dropped (nested block comments too); a string is one literal token that
carries the expressions it interpolates; `@Name` is an annotation token; `#if` / `#else` / `#endif` lines are dropped. No
dependency: a source whose brackets do not pair, or with an unclosed string or comment, is a ValueError naming the line."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

CLOSER = {"(": ")", "[": "]", "{": "}"}
OPERATORS = ("===", "!==", "..<", "...", "?.", "?:", "??", "->", "==", "!=", "<=", ">=", "&&", "||", "+=", "-=", "*=", "/=",
             "%=", "..", "++", "--", "!!", "::")  # `>>` is two tokens: it closes two generics far more often than it shifts
BLANK = re.compile(r"[ \t\r]+|\\\n")
DIRECTIVE = re.compile(r"#(?:if|elseif|else|endif)\b[^\n]*")
NUMBER = re.compile(r"0[xXbBoO][0-9a-fA-F_]+[uUL]*|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?[fFuUL]*")
WORD = re.compile(r"`[^`\n]+`|#?[^\W\d]\w*|\$\w+")
ANNOTATION = re.compile(r"@(?:\w+:)?[\w.]+")
STRING_START = {"swift": re.compile(r'(#*)("""|")'), "kotlin": re.compile(r'()("""|")')}
CHARACTER = re.compile(r"'(?:\\u[0-9a-fA-F]{4}|\\.|[^'\\\n])'")
KOTLIN_NAME = re.compile(r"\$([^\W\d]\w*)")


@dataclass(frozen=True)
class Node:
    """One token or group. `kind`: id, num, str, op, note (an annotation) or group (`text` its opening bracket, `items` its
    contents; a str's `items` are its interpolations, each a `{` group)."""
    kind: str
    text: str
    line: int
    spaced: bool      # white space or a comment before it
    first: bool       # the first on its line
    items: Tuple["Node", ...] = ()
    end: int = 0      # a group's closing line

    def opens(self, bracket: str) -> bool:
        return self.kind == "group" and self.text == bracket


class Lexer:
    def __init__(self, language: str, text: str) -> None:
        self.language, self.text = language, text
        self.at, self.line = 0, 1
        self.spaced, self.first = False, True

    def refuse(self, why: str) -> "ValueError":
        return ValueError(f"line {self.line}: {why}")

    def take(self, length: int) -> str:
        found = self.text[self.at:self.at + length]
        self.at += length
        self.line += found.count("\n")
        return found

    def skip(self) -> None:
        """Past white space, comments and compiler directives, noting a new line."""
        self.spaced = False
        while self.at < len(self.text):
            blank = BLANK.match(self.text, self.at) or DIRECTIVE.match(self.text, self.at)
            if blank:
                self.take(len(blank.group(0)))
            elif self.text[self.at] == "\n":
                self.take(1)
                self.first = True
            elif self.text.startswith("//", self.at):
                self.take((self.text + "\n").find("\n", self.at) - self.at)
            elif self.text.startswith("/*", self.at):
                self.comment()
            else:
                return
            self.spaced = True

    def comment(self) -> None:
        depth = 0
        for found in re.compile(r"/\*|\*/").finditer(self.text, self.at):
            depth += 1 if found.group(0) == "/*" else -1
            if not depth:
                self.take(found.end() - self.at)
                return
        raise self.refuse("an unclosed comment")

    def node(self, kind: str, text: str, line: int, items: Tuple[Node, ...] = (), end: int = 0) -> Node:
        return Node(kind, text, line, self.spaced, self.first, items, end)

    def group(self, close: str) -> List[Node]:
        """The nodes up to `close` ('' at the file's end), the closer taken."""
        out: List[Node] = []
        while not self.closed(close):
            out.append(self.one(self.text[self.at]))
        return out

    def closed(self, close: str) -> bool:
        """Past the space ahead: whether the group ends here, its closer taken."""
        self.skip()
        if self.at >= len(self.text):
            if close:
                raise self.refuse(f"`{close}` expected before the end of the file")
            return True
        char = self.text[self.at]
        if char not in ")]}":
            return False
        if char != close:
            raise self.refuse(f"a `{char}` closing nothing")
        self.take(1)
        return True

    def one(self, char: str) -> Node:
        line, spaced, first = self.line, self.spaced, self.first
        self.first = False
        if char in CLOSER:
            self.take(1)
            items = tuple(self.group(CLOSER[char]))
            return Node("group", char, line, spaced, first, items, self.line)
        string = STRING_START[self.language].match(self.text, self.at)
        if string:
            items = tuple(self.string(string.group(1), string.group(2)))
            return Node("str", self.text[string.start():self.at], line, spaced, first, items)
        return Node(*self.word(), line, spaced, first)

    def word(self) -> Tuple[str, str]:
        for kind, pattern in (("str", CHARACTER), ("num", NUMBER), ("id", WORD), ("note", ANNOTATION)):
            found = pattern.match(self.text, self.at)
            if found:
                return kind, self.take(len(found.group(0))).strip("`")
        operator = next((op for op in OPERATORS if self.text.startswith(op, self.at)), self.text[self.at])
        return "op", self.take(len(operator))

    def string(self, hashes: str, quote: str) -> List[Node]:
        """A string's interpolated expressions, the string taken whole: Swift `\\(x)`, Kotlin `${x}` and `$x`."""
        self.take(len(hashes) + len(quote))
        end, found = quote + hashes, []
        more = '"' if quote == '"""' and not hashes else "\0"  # a raw string ends at the last three of a run of quotes
        escaped = self.language == "swift" or quote == '"'  # Kotlin's raw string has no escapes
        while not self.text.startswith(end, self.at) or self.text.startswith(more, self.at + len(end)):
            if self.at >= len(self.text):
                raise self.refuse("an unclosed string")
            part = self.string_part("\\" + hashes, escaped)
            if part is not None:
                found.append(part)
        self.take(len(end))
        return found

    def string_part(self, escape: str, escaped: bool) -> Optional[Node]:
        """One step through a string: an interpolation's node, else an escape or a character passed over."""
        swift = self.language == "swift"
        opening = escape + "(" if swift else "${"
        if self.text.startswith(opening, self.at):
            return self.interpolation(len(opening), ")" if swift else "}")
        name = None if swift else KOTLIN_NAME.match(self.text, self.at)
        if name:
            line = self.line
            self.take(len(name.group(0)))
            return Node("group", "{", line, False, False, (Node("id", name.group(1), line, False, False),), line)
        self.take(len(escape) + 1 if escaped and self.text.startswith(escape, self.at) else 1)
        return None

    def interpolation(self, opening: int, close: str) -> Node:
        line = self.line
        self.take(opening)
        return Node("group", "{", line, False, False, tuple(self.group(close)), self.line)


def tree(language: str, text: str) -> Tuple[Node, ...]:
    """A source's nodes; ValueError when it cannot be read or nests past the recursion limit."""
    try:
        return tuple(Lexer(language, text).group(""))
    except RecursionError:
        raise ValueError("nested too deep to read") from None
