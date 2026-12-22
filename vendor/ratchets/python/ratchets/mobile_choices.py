"""THE CHOICES OF A SWIFT OR KOTLIN FUNCTION (model.Choice; the owner, 2026-12-22), read from its body's text (mobile_facts.py:
comments and strings blanked) for the `mixed` rule (design_lint.py):

  value         a line's `&&` / `||` / `??` / `?:` / ternaries, judged by every effect candidate on that line (the text gives no
                expression's extent): no decision when the line holds none
  higher-order  a collection method handed a closure (`.forEach {`, `.filter {`, Swift's `.first(where: {`): the loop (and
                condition) it stands for, counted when its closure reaches an effect

A single-call loop stays a decision here: the owner kept that reading to Python and JS."""
from __future__ import annotations

import re
from typing import Callable, List, Tuple

from ratchets.model import HIGHER_ORDER, VALUE, Choice

# the operators mobile_facts.DECISIONS counts that choose a value (the same patterns, so a free one is one it counted)
VALUE_OPERATORS = {"swift": re.compile(r"&&|\|\||\?\?|\s\?\s"), "kotlin": re.compile(r"&&|\|\||\?:")}
# the collection methods standing for a loop (1) or a loop and its condition (2)
HIGHER_ORDER_METHODS = {
    "swift": {"forEach": 1, "map": 1, "compactMap": 1, "flatMap": 1, "filter": 2, "first": 2, "contains": 2, "allSatisfy": 2},
    "kotlin": {"forEach": 1, "map": 1, "mapNotNull": 1, "flatMap": 1, "filter": 2, "filterNot": 2, "find": 2, "first": 2,
               "firstOrNull": 2, "any": 2, "all": 2, "none": 2, "count": 2},
}
HIGHER_ORDER_CALL = re.compile(r"\.(\w+)\s*(?:\(\s*(?:where\s*:\s*)?)?\{")


def choices_of(language: str, body: str, candidates: Callable[[str], Tuple[str, ...]],
               group_end: Callable[[str, int], int]) -> Tuple[Choice, ...]:
    """A function body's value choices (a line at a time) and higher-order calls (each closure's text: `group_end(text, at)` the
    index after the brace group opened at `at`), in source order; `candidates` the effect candidates of a stretch of the body."""
    out: List[Tuple[int, Choice]] = []
    at = 0
    for line in body.split("\n"):
        operators = len(VALUE_OPERATORS[language].findall(line))
        if operators:
            out.append((at, Choice(VALUE, operators, candidates(line))))
        at += len(line) + 1
    methods = HIGHER_ORDER_METHODS[language]
    for m in HIGHER_ORDER_CALL.finditer(body):
        if m.group(1) in methods:
            closure = body[m.end() - 1:group_end(body, m.end() - 1)]
            out.append((m.start(), Choice(HIGHER_ORDER, methods[m.group(1)], candidates(closure))))
    return tuple(choice for _, choice in sorted(out, key=lambda pair: pair[0]))
