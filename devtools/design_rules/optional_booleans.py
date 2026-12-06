"""THE OPTIONAL-BOOLEAN RULE (the owner, 2026-12-05: "no optional booleans if possible (unless for serialization / wire
format) - use enums"; CLAUDE.md, "Design rules"): a three-state value (yes / no / unknown) is a named enum whose cases
say what they mean, never a boolean that may be absent:

  Scala        `Option[Boolean]`                                          (counted from the text, comments and strings left out)
  Python       `Optional[bool]`, `bool | None`, `Union[bool, None]`       (counted from the `ast`)
  JS/TS        `boolean | null`, `boolean | undefined`, `flag?: boolean`  (counted by scripts/js-quality/facts.js)
  Swift        `Bool?`, `Optional<Bool>`                                  (counted from the text, comments and strings left out)
  Kotlin       `Boolean?`                                                 (counted from the text, comments and strings left out)

A file's count is its row `optional-boolean <file>` of test/resources/design-baseline.tsv: frozen, only falling, a new
one needing `Design: <why>` (a serialization or wire case, where the enum is converted at the adapter edge). A file whose
whole job is a wire format or codec takes a dated row of test/resources/design-exemptions.tsv instead."""
from __future__ import annotations

import ast
import re
from typing import Iterable, List, Set, Tuple

from model import Module

KIND = "optional-boolean"
SCALA_OPTION_BOOLEAN = re.compile(r"\bOption\[\s*(?:(?:java\.lang|scala)\.)?Boolean\s*\]")
SCALA_NOT_CODE = re.compile(r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*[\s\S]*?\*/|\'(?:\\.|[^\'\\\n])+\'')
SWIFT_OPTIONAL_BOOLEAN = re.compile(r"\bBool\s*\?|\bOptional\s*<\s*Bool\s*>")
KOTLIN_OPTIONAL_BOOLEAN = re.compile(r"\bBoolean\s*\?")
Row = Tuple[str, str, float]


def code_of(text: str) -> str:
    """A source's code: its comments, strings and character literals blanked (Scala, Swift and Kotlin share the shapes)."""
    return SCALA_NOT_CODE.sub(" ", text)


def scala_count(text: str) -> int:
    """The `Option[Boolean]` types of a Scala source's code: its comments, strings and character literals left out."""
    return len(SCALA_OPTION_BOOLEAN.findall(code_of(text)))


def swift_count(text: str) -> int:
    """The `Bool?` and `Optional<Bool>` types of a Swift source's code: its comments and strings left out."""
    return len(SWIFT_OPTIONAL_BOOLEAN.findall(code_of(text)))


def kotlin_count(text: str) -> int:
    """The `Boolean?` types of a Kotlin source's code: its comments, strings and character literals left out."""
    return len(KOTLIN_OPTIONAL_BOOLEAN.findall(code_of(text)))


def union_members(node: ast.expr) -> List[ast.expr]:
    """The operands of a `a | b | c` chain, flattened."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return union_members(node.left) + union_members(node.right)
    return [node]


def is_name(node: ast.expr, name: str) -> bool:
    return (isinstance(node, ast.Name) and node.id == name) or (isinstance(node, ast.Attribute) and node.attr == name)


def is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def subscript_members(node: ast.Subscript) -> List[ast.expr]:
    inner = node.slice
    return list(inner.elts) if isinstance(inner, ast.Tuple) else [inner]


def has_bool(members: List[ast.expr]) -> bool:
    return any(is_name(m, "bool") for m in members)


def bool_or_none(members: List[ast.expr]) -> bool:
    return has_bool(members) and any(is_none(m) for m in members)


def optional_boolean(node: ast.AST) -> bool:
    """Whether one node is a three-state boolean type: `bool | None`, `Optional[bool]` or `Union[bool, None]`."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return bool_or_none(union_members(node))
    if isinstance(node, ast.Subscript) and is_name(node.value, "Optional"):
        return has_bool(subscript_members(node))
    return isinstance(node, ast.Subscript) and is_name(node.value, "Union") and bool_or_none(subscript_members(node))


def python_count(tree: ast.AST) -> int:
    """The three-state boolean types of a Python module; a `bool | None | int` chain counts once, at its top."""
    inner: Set[int] = set()
    count = 0
    for node in ast.walk(tree):
        if id(node) in inner:
            continue
        if optional_boolean(node):
            count += 1
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            inner.update(id(m) for m in ast.walk(node) if m is not node and isinstance(m, ast.BinOp))
    return count


def rows(modules: Iterable[Module]) -> List[Row]:
    return [(KIND, m.path, m.optional_booleans) for m in modules if m.optional_booleans]
