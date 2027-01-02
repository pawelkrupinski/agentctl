"""THE KOTLIN FRONT END of the concept measure: every `fun`, `init`, secondary constructor and property accessor with a body
(a block or `= expression`), qualified by its types and holders, its shape concept_mobile.py's. Lambdas stay part of their
holder."""
from __future__ import annotations

from typing import List, Optional

from ratchets import concept_mobile
from ratchets.concept_mobile import Declared, Function
from ratchets.concept_mobile_structure import MODIFIERS, Nodes, skip_type, statements, text_at
from ratchets.concept_units import Unit

TYPES = frozenset("class interface object".split())
STARTS = TYPES | frozenset("fun val var init constructor typealias".split())
COMPOSABLE = "@Composable"


def composable(nodes: Nodes, at: int) -> bool:
    """Whether `@Composable` annotates the declaration at `at`: looked for back over its annotations and modifiers."""
    for node in reversed(nodes[max(0, at - 12):at]):
        if node.text == COMPOSABLE:
            return True
        if not (node.kind == "note" or node.opens("(") or node.text in MODIFIERS):
            return False
    return False


def body_at(nodes: Nodes, at: int, signature: int, name: str, parameters: Nodes) -> Optional[Declared]:
    """The function whose signature ends at `signature`: a `{` block, or `=` and its expression."""
    if signature >= len(nodes):
        return None
    opening = nodes[signature]
    layout = composable(nodes, at)
    if opening.opens("{"):
        found = Function(name, nodes[at].line, opening.end, opening.items, tuple(parameters), layout)
        return Declared(name, opening.items, found, opening)
    rest = statements(nodes[signature + 1:]) if opening.text == "=" else []
    if not rest:
        return None
    expression = tuple(rest[0])
    end = max(node.end or node.line for node in expression)
    return Declared(name, (), Function(name, nodes[at].line, end, expression, tuple(parameters), layout))


def after_types(nodes: Nodes, at: int) -> int:
    """Past a return type and a `where` clause."""
    if text_at(nodes, at) == ":":
        at = skip_type(nodes, at + 1)
    while text_at(nodes, at) == "where" or text_at(nodes, at) == ",":
        at = skip_type(nodes, at + 3)
    return at


def fun_at(nodes: Nodes, at: int) -> Optional[Declared]:
    """`fun <T> Receiver.name(…): Type`."""
    opening = next((i for i in range(at + 1, min(at + 40, len(nodes)))
                    if nodes[i].opens("(") and nodes[i - 1].kind == "id" and nodes[i - 1].text != "fun"), None)
    if opening is None:
        return None
    return body_at(nodes, at, after_types(nodes, opening + 1), nodes[opening - 1].text, nodes[opening].items)


def type_at(nodes: Nodes, at: int) -> Optional[Declared]:
    named = text_at(nodes, at + 1)
    name = named if at + 1 < len(nodes) and nodes[at + 1].kind == "id" and not nodes[at + 1].first else ""
    for i in range(at + 1, len(nodes)):
        if nodes[i].opens("{"):
            return Declared(name, nodes[i].items, closer=nodes[i])
        if nodes[i].first and (nodes[i].text in STARTS or nodes[i].text in MODIFIERS or nodes[i].kind == "note"):
            return None
    return None


def constructor_at(nodes: Nodes, at: int) -> Optional[Declared]:
    """`constructor(…) : this(…) { … }`."""
    if at + 1 >= len(nodes) or not nodes[at + 1].opens("("):
        return None
    brace = at + 2
    if text_at(nodes, brace) == ":":
        brace += 3
    return body_at(nodes, at, brace, "constructor", nodes[at + 1].items) if text_at(nodes, brace) == "{" else None


def accessor_at(nodes: Nodes, at: int) -> Optional[Declared]:
    """A property's `get()` / `set(value)`, named after the property."""
    if not (at + 1 < len(nodes) and nodes[at].first and nodes[at + 1].opens("(")):
        return None
    owner = next((nodes[i + 1].text for i in range(at - 1, 0, -1) if nodes[i].text in ("val", "var")), "")
    parameters = tuple(nodes[at + 1].items)
    return body_at(nodes, at, after_types(nodes, at + 2), f"{owner}.{nodes[at].text}", parameters)


def find(nodes: Nodes, at: int) -> Optional[Declared]:
    node = nodes[at]
    if node.kind != "id" or text_at(nodes, at - 1) in (".", "::"):
        return None
    if node.text in TYPES:
        return type_at(nodes, at)
    if node.text == "fun":
        return fun_at(nodes, at)
    if node.text == "init" and text_at(nodes, at + 1) == "{":
        return body_at(nodes, at, at + 1, "init", ())
    if node.text == "constructor":
        return constructor_at(nodes, at)
    return accessor_at(nodes, at) if node.text in ("get", "set") else None


def functions(path: str, source: str) -> List[Function]:
    return concept_mobile.functions("kotlin", path, source, find)


def units(path: str, source: str) -> List[Unit]:
    """The concept units of one Kotlin source; a ValueError naming it when it cannot be read."""
    return concept_mobile.units("kotlin", path, source, find)
