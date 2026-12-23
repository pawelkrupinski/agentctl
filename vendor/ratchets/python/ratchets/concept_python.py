"""THE PYTHON FRONT END of the concept measure: every `def` of a source as a concept unit (concept_units.py), its shape read from
the stdlib `ast`. A nested def is a unit of its own and, inside its holder, the token `def` and its body (a closure is part of
its holder's concept). Canonicalised where the order cannot matter: keyword arguments by keyword, the two operands of a lone
`==` / `!=` / `is` / `is not`. A source that does not parse has no unit (the quality gate refuses it)."""
from __future__ import annotations

import ast
from typing import Iterator, List, Optional, Set, Tuple, Union

from ratchets.concept_units import MODULE, Unit

FunctionNode = Union[ast.FunctionDef, ast.AsyncFunctionDef]
SKIPPED_FIELDS = {"ctx", "type_comment", "annotation", "returns", "decorator_list", "type_params", "kind"}
SYMMETRIC = (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)
LOGIC = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.Match, ast.comprehension, ast.BoolOp, ast.BinOp,
         ast.Compare, ast.Subscript)  # a decision, a loop or a computation: a list of calls alone (a parser's arguments) is a table
Token = Tuple[str, int]


def bound_name(node: ast.AST, holder: ast.AST) -> Optional[str]:
    """The name one node binds: a parameter, a stored name, an inner def or class, an `except` or `import` name; else none."""
    if isinstance(node, ast.arg):
        return node.arg
    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
        return node.id
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node is not holder:
        return node.name
    if isinstance(node, ast.ExceptHandler) and node.name:
        return node.name
    if isinstance(node, ast.alias):
        return (node.asname or node.name).split(".")[0]
    return None


def bound_names(holder: ast.AST) -> Set[str]:
    """The names a def (or a module's script statements) binds anywhere in it, its inner defs' parameters too."""
    return {name for node in ast.walk(holder) for name in [bound_name(node, holder)] if name is not None}


class Shaper:
    """One def's shape, walked once."""

    def __init__(self, bound: Set[str]) -> None:
        self.bound = bound
        self.order: List[str] = []
        self.literals: List[str] = []

    def name(self, text: str) -> str:
        if text not in self.bound:
            return text
        if text not in self.order:
            self.order.append(text)
        return f"${self.order.index(text)}"

    def literal(self, node: ast.Constant) -> str:
        self.literals.append(repr(node.value))
        value = node.value
        if value is None or value is Ellipsis:
            return f"<{value}>"
        return "<bool>" if isinstance(value, bool) else "<num>" if isinstance(value, (int, float, complex)) else "<str>"

    def leaf(self, node: ast.AST) -> Optional[str]:
        """A node standing for one token: a name, an attribute's member (after its value), a literal."""
        if isinstance(node, ast.Name):
            return self.name(node.id)
        if isinstance(node, ast.Constant):
            return self.literal(node)
        if isinstance(node, ast.arg):
            return self.name(node.arg)
        return None

    def tokens(self, node: ast.AST, line: int) -> Iterator[Token]:
        line = getattr(node, "lineno", line)
        leaf = self.leaf(node)
        if leaf is not None:
            yield leaf, line
            return
        yield type(node).__name__, line
        for child in self.children(node):
            if isinstance(child, str):
                yield child, line
            else:
                yield from self.tokens(child, line)

    def anonymous(self, node: ast.AST) -> Tuple[str, ...]:
        """A node's shape with every bound name one placeholder: an order of operands two renamed copies agree on."""
        return tuple("$" if token.startswith("$") else token for token, _ in Shaper(self.bound).tokens(node, 0))

    def children(self, node: ast.AST) -> Iterator[Union[ast.AST, str]]:
        """A node's children in a canonical order, with the strings standing for its named parts."""
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], SYMMETRIC):
            yield node.ops[0]
            yield from sorted((node.left, node.comparators[0]), key=self.anonymous)
            return
        if isinstance(node, ast.Call):
            yield node.func
            yield from node.args
            yield from sorted(node.keywords, key=lambda k: k.arg or "")
            return
        for field, value in ast.iter_fields(node):
            yield from self.field(node, field, value)

    def field(self, node: ast.AST, field: str, value: object) -> Iterator[Union[ast.AST, str]]:
        if field in SKIPPED_FIELDS or value is None:
            return
        if isinstance(value, list):
            yield from (item for item in body_of(node, field, value) if isinstance(item, (ast.AST, str)))
        elif isinstance(value, ast.AST):
            yield value
        elif isinstance(value, str):
            yield self.part(node, field, value)

    def part(self, node: ast.AST, field: str, text: str) -> str:
        """A named part: a def's or class's own name, a global's, a keyword's, an attribute's member."""
        if field == "name" and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)):
            return self.name(text)
        if field in ("asname", "name") and isinstance(node, ast.alias):
            return self.name((node.asname or text).split(".")[0])
        if field == "attr":
            return "." + text
        return f"{field}={text}"


def body_of(node: ast.AST, field: str, value: List[object]) -> List[object]:
    """A list field, a docstring left out of a body."""
    if field == "body" and value and is_docstring(value[0]):
        return value[1:]
    return value


def is_docstring(statement: object) -> bool:
    return (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str))


def span_of(holder: ast.AST, body: List[ast.stmt]) -> Tuple[int, int]:
    """A unit's first and last line: its def's, or (a module's statements) its first and last statement's."""
    if isinstance(holder, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return holder.lineno, holder.end_lineno or holder.lineno
    return body[0].lineno, body[-1].end_lineno or body[-1].lineno


def unit_of(path: str, qualified: str, holder: ast.AST, body: List[ast.stmt], parameters: List[ast.arg]) -> Unit:
    shaper = Shaper(bound_names(holder))
    for argument in parameters:
        shaper.name(argument.arg)
    start, end = span_of(holder, body)
    tokens = [token for statement in body for token in shaper.tokens(statement, start)]
    block = ast.Module(body=body, type_ignores=[])
    return Unit(file=path, name=qualified, start=start, end=end, shape=tuple(t for t, _ in tokens), lines=tuple(n for _, n in tokens),
                bound=tuple(shaper.order), literals=tuple(shaper.literals),
                statements=sum(isinstance(n, ast.stmt) for n in ast.walk(block)), logic=any(isinstance(n, LOGIC) for n in ast.walk(block)))


def function_unit(path: str, qualified: str, function: FunctionNode) -> Unit:
    arguments = function.args
    body = body_of(function, "body", list(function.body))
    return unit_of(path, qualified, function, body, arguments.posonlyargs + arguments.args + arguments.kwonlyargs)  # type: ignore[arg-type]


def is_bootstrap(statement: ast.stmt) -> bool:
    """A script's header, no logic: an import, a def or class (units of their own), a `sys.path` edit, the docstring."""
    if isinstance(statement, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return True
    call = statement.value if isinstance(statement, ast.Expr) else None
    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Attribute):
        return call.func.value.attr == "path" and isinstance(call.func.value.value, ast.Name) and call.func.value.value.id == "sys"
    return is_docstring(statement)


def script_unit(path: str, tree: ast.Module) -> Optional[Unit]:
    """A module's own statements as one unit (MODULE): a script's logic written at the top level, its header left out. It holds
    no def (the defs are units of their own); none when no statement is left."""
    body = [statement for statement in tree.body if not is_bootstrap(statement)]
    if not body:
        return None
    holder = ast.Module(body=body, type_ignores=[])
    return unit_of(path, MODULE, holder, body, [])


def defs_of(node: ast.AST, prefix: str) -> Iterator[Tuple[str, FunctionNode]]:
    """Every def under a node, qualified by its classes and holders."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield prefix + child.name, child
            yield from defs_of(child, f"{prefix}{child.name}.")
        elif isinstance(child, ast.ClassDef):
            yield from defs_of(child, f"{prefix}{child.name}.")
        else:
            yield from defs_of(child, prefix)


def units(path: str, source: str) -> List[Unit]:
    """The concept units of one Python source; a ValueError naming it when it does not parse or nests past the recursion
    limit (could not measure: no units would read as every duplicate in it gone)."""
    try:
        tree = ast.parse(source)
        script = script_unit(path, tree)
        return [function_unit(path, name, function) for name, function in defs_of(tree, "")] + ([script] if script else [])
    except (SyntaxError, ValueError, RecursionError) as error:
        raise ValueError(f"{path}: could not read its concept units: {type(error).__name__}: {error}") from None
