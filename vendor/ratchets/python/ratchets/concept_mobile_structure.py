"""HOW THE SWIFT AND KOTLIN SHAPE (concept_mobile.py) READS A TOKEN TREE's structure: which `<` opens a generic, where a type
ends, what separates a list's elements, where a statement starts, and which words are a language's own."""
from __future__ import annotations

from typing import List, Optional, Sequence

from ratchets.concept_mobile_lex import Node

Nodes = Sequence[Node]
MODIFIERS = frozenset("private fileprivate internal public open override final lateinit weak unowned mutating nonmutating "
                      "suspend inline noinline crossinline reified tailrec operator infix indirect required convenience "
                      "nonisolated inout vararg".split())
TYPE_PREFIXES = frozenset("inout some any suspend vararg isolated sending".split())
BINDERS = frozenset("let var val".split())
WORDS = {"true": "<bool>", "false": "<bool>", "nil": "<null>", "null": "<null>"}
KEYWORDS = frozenset("if else guard for while when switch case default return try catch throw throws break continue defer repeat do "
                     "in is as await async".split())
LOGIC = frozenset("if guard for while when switch catch && || ?? ?: ? ! + - * / % == != === !== < > <= >= += -= *= /= %= .. "
                  "..< ... is Index".split())
CONTINUES_AFTER = frozenset(". ?. ?: ?? && || + - * / % = == != < > <= >= += -= *= /= , -> :: ? : else".split())
CONTINUES_BEFORE = frozenset(". ?. ?: ?? && || == != + * / % = : ? else -> where as".split())
GENERIC_BODY = frozenset(", . ? * & : ->".split())
AFTER_GENERIC = frozenset(", . ? ?. ?: ?? = ( [ { :: & !".split())


def generic_end(nodes: Nodes, at: int) -> Optional[int]:
    """The index after the `<...>` opening at `at`, or None when that `<` compares."""
    depth = 0
    for i in range(at, len(nodes)):
        depth += (nodes[i].text == "<") - (nodes[i].text == ">")
        if not depth:
            return i + 1 if ends_generic(nodes, i + 1) else None
        if not in_generic(nodes[i]):
            break
    return None


def ends_generic(nodes: Nodes, at: int) -> bool:
    """Whether what follows a `>` can follow a generic."""
    return at >= len(nodes) or nodes[at].first or nodes[at].text in AFTER_GENERIC


def in_generic(node: Node) -> bool:
    """Whether a node can sit between a generic's `<` and `>`."""
    named = node.kind in ("id", "group", "note") and not node.opens("{")
    return named or node.text in GENERIC_BODY or node.text in ("<", ">")


def text_at(nodes: Nodes, at: int) -> str:
    """The text of the node at `at` (a group's its opening bracket), '' past the end."""
    return nodes[at].text if 0 <= at < len(nodes) else ""


def type_atom(nodes: Nodes, at: int) -> int:
    """The index after a type's own first part: its attributes and specifiers, then a name or a bracketed type."""
    while at < len(nodes) and (nodes[at].kind == "note" or nodes[at].text in TYPE_PREFIXES):
        at += 1
        if text_at(nodes, at) == "(" and nodes[at - 1].kind == "note" and not nodes[at].spaced:
            at += 1
    return at + 1


def type_suffix(nodes: Nodes, at: int) -> Optional[int]:
    """The index after the one suffix a type has at `at`; None when the type ends there."""
    text = text_at(nodes, at)
    if text == "." or text == "&":
        return at + 2
    if text == "<":
        return generic_end(nodes, at)
    if text == "(" and text_at(nodes, at - 1) == ".":
        return at + 1
    if text == "->":
        return skip_type(nodes, at + 1)
    if text in ("?", "??", "!", "throws", "async", "rethrows"):
        return at + 1
    return None


def skip_type(nodes: Nodes, at: int) -> int:
    """The index after the type starting at `at`."""
    at = type_atom(nodes, at)
    while True:
        after = type_suffix(nodes, at)
        if after is None:
            return at
        at = after


def split_on(nodes: Nodes, separator: str) -> List[List[Node]]:
    """The nodes between each `separator` of this level, generics' commas kept inside their element."""
    out: List[List[Node]] = [[]]
    depth = 0
    for i, node in enumerate(nodes):
        depth += (node.text == "<" and not node.spaced and generic_end(nodes, i) is not None) - (node.text == ">" and depth > 0)
        if node.text == separator and node.kind == "op" and not depth:
            out.append([])
        else:
            out[-1].append(node)
    return [part for part in out if part]


def continues(previous: Node, node: Node) -> bool:
    """Whether a node starting a line goes on with the statement before it."""
    return (previous.text in CONTINUES_AFTER and previous.kind != "str") or (node.text in CONTINUES_BEFORE and node.kind != "str")


def statements(nodes: Nodes) -> List[List[Node]]:
    """A block's statements: its lines (an operator at either side of a break joining them) and its `;`s."""
    out: List[List[Node]] = []
    fresh = True
    for node in nodes:
        if node.text == ";":
            fresh = True
            continue
        if fresh or (node.first and not continues(out[-1][-1], node)):
            out.append([])
        out[-1].append(node)
        fresh = False
    return out


def statement_count(nodes: Nodes) -> int:
    """A body's statements, its blocks' nested ones included."""
    return len(statements(nodes)) + sum(blocks_count(node) for node in nodes)


def blocks_count(node: Node) -> int:
    return statement_count(node.items) if node.opens("{") else sum(blocks_count(item) for item in node.items)
