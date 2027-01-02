"""THE SWIFT FRONT END of the concept measure: every `func`, `init`, `deinit`, `subscript` and computed `var` with a body,
qualified by its types and holders, its shape concept_mobile.py's. Closures stay part of their holder."""
from __future__ import annotations

from typing import List, Optional

from ratchets import concept_mobile
from ratchets.concept_mobile import Declared, Function
from ratchets.concept_mobile_structure import Nodes, skip_type, text_at
from ratchets.concept_units import Unit

TYPES = frozenset("class struct enum protocol actor extension".split())
STARTS = TYPES | frozenset("func var let init deinit subscript case".split())
LAYOUT = frozenset("View Scene Widget ToolbarContent Commands".split())


def brace_from(nodes: Nodes, at: int) -> Optional[int]:
    """The `{` opening the body of the declaration whose signature goes on at `at`: none when another declaration starts
    first (a protocol's requirement)."""
    while at < len(nodes) and not nodes[at].opens("{"):
        if nodes[at].first and (nodes[at].text in STARTS or nodes[at].kind == "note"):
            return None
        at += 1
    return at if at < len(nodes) else None


def layout_type(nodes: Nodes, start: int, end: int) -> bool:
    return any(node.text in LAYOUT for node in nodes[start:end])


def function(nodes: Nodes, at: int, name: str, parameters: Nodes, signature: int) -> Optional[Declared]:
    brace = brace_from(nodes, signature)
    if brace is None:
        return None
    body = nodes[brace]
    found = Function(name, nodes[at].line, body.end, body.items, tuple(parameters), layout_type(nodes, signature, brace))
    return Declared(name, body.items, found, body)


def type_at(nodes: Nodes, at: int) -> Optional[Declared]:
    if at + 1 >= len(nodes) or nodes[at + 1].kind != "id" or nodes[at + 1].text in STARTS:
        return None
    brace = brace_from(nodes, at + 2)
    return None if brace is None else Declared(nodes[at + 1].text, nodes[brace].items, closer=nodes[brace])


def callable_at(nodes: Nodes, at: int) -> Optional[Declared]:
    """`func name(…)`, `init(…)`, `subscript(…)`."""
    opening = next((i for i in range(at + 1, min(at + 40, len(nodes))) if nodes[i].opens("(")), None)
    if opening is None:
        return None
    name = text_at(nodes, at + 1) if nodes[at].text == "func" else nodes[at].text
    return function(nodes, at, name, nodes[opening].items, opening + 1)


def computed(nodes: Nodes, at: int) -> Optional[Declared]:
    """`var name: Type { … }`: a property with a body."""
    if text_at(nodes, at + 2) != ":":
        return None
    brace = skip_type(nodes, at + 3)
    if brace >= len(nodes) or not nodes[brace].opens("{"):
        return None
    body = nodes[brace]
    if all(node.text in ("get", "set") for node in body.items):
        return None  # a protocol's requirement
    found = Function(nodes[at + 1].text, nodes[at].line, body.end, body.items, layout=layout_type(nodes, at + 3, brace))
    return Declared(found.name, body.items, found, body)


def find(nodes: Nodes, at: int) -> Optional[Declared]:
    node = nodes[at]
    if node.kind != "id" or text_at(nodes, at - 1) == ".":
        return None
    if node.text in TYPES:
        return type_at(nodes, at)
    if node.text in ("func", "init", "subscript"):
        return callable_at(nodes, at)
    if node.text == "deinit":
        return function(nodes, at, node.text, (), at + 1)
    return computed(nodes, at) if node.text == "var" else None


def functions(path: str, source: str) -> List[Function]:
    return concept_mobile.functions("swift", path, source, find)


def units(path: str, source: str) -> List[Unit]:
    """The concept units of one Swift source; a ValueError naming it when it cannot be read."""
    return concept_mobile.units("swift", path, source, find)
