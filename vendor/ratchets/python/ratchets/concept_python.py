"""THE PYTHON FRONT END of the concept measure: every `def` of a source as a concept unit (concept_units.py), its shape read from
the stdlib `ast`. A nested def is a unit of its own and, inside its holder, the token `def` and its body (a closure is part of
its holder's concept). Canonicalised where the order cannot matter: keyword arguments by keyword, the two operands of a lone
`==` / `!=` / `is` / `is not`. A source that does not parse has no unit (the quality gate refuses it)."""
from __future__ import annotations

import ast
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple, Union

from ratchets.concept_units import MODULE, Unit

FunctionNode = Union[ast.FunctionDef, ast.AsyncFunctionDef]
SKIPPED_FIELDS = {"ctx", "type_comment", "annotation", "returns", "decorator_list", "type_params", "kind"}
SYMMETRIC = (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)
LOGIC = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.Match, ast.comprehension, ast.BoolOp, ast.BinOp,
         ast.Compare, ast.Subscript)  # a decision, a loop or a computation: a list of calls alone (a parser's arguments) is a table
Token = Tuple[str, int]
# path arithmetic: what works out a path from the script's own (`__file__`) and literals alone, locating the script, no concept
PATH_CALLS = frozenset({"os.path.dirname", "os.path.abspath", "os.path.realpath", "os.path.normpath", "os.path.join", "os.fspath",
                        "Path", "pathlib.Path", "str"})
PATH_METHODS = frozenset({"resolve", "absolute"})
PATH_MEMBERS = frozenset({"parent", "parents"})
SCRIPT_PATH = "script-path"  # the one token a located path is in a shape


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


def dotted_name(node: ast.expr) -> Optional[str]:
    """`a.b.c` of a chain of attributes on a name; else none."""
    parts: List[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else None


def path_arithmetic(node: ast.expr, known: Set[str]) -> bool:
    """Whether an expression is path arithmetic over `__file__`, the `known` located constants and literals alone: os.path's
    and pathlib's joins, parents and resolutions, `/`, `str()`."""
    step = PATH_STEPS.get(type(node))
    return step is not None and step(node, known)


def path_name(node: ast.Name, known: Set[str]) -> bool:
    return node.id == "__file__" or node.id in known


def path_literal(node: ast.Constant, known: Set[str]) -> bool:
    return isinstance(node.value, (str, int)) and not isinstance(node.value, bool)


def path_call(node: ast.Call, known: Set[str]) -> bool:
    """A call of os.path's or pathlib's path functions, or a path's `resolve()` / `absolute()`, over path arithmetic alone."""
    callee = node.func
    through = (dotted_name(callee) in PATH_CALLS
               or isinstance(callee, ast.Attribute) and callee.attr in PATH_METHODS and path_arithmetic(callee.value, known))
    return through and not node.keywords and all(path_arithmetic(argument, known) for argument in node.args)


def path_member(node: ast.Attribute, known: Set[str]) -> bool:
    return node.attr in PATH_MEMBERS and path_arithmetic(node.value, known)


def path_item(node: ast.Subscript, known: Set[str]) -> bool:
    return path_arithmetic(node.value, known) and path_arithmetic(node.slice, known)


def path_join(node: ast.BinOp, known: Set[str]) -> bool:
    return isinstance(node.op, (ast.Div, ast.Add)) and path_arithmetic(node.left, known) and path_arithmetic(node.right, known)


PATH_STEPS: Dict[type, Callable[[Any, Set[str]], bool]] = {
    ast.Name: path_name, ast.Constant: path_literal, ast.Call: path_call, ast.Attribute: path_member, ast.Subscript: path_item,
    ast.BinOp: path_join}


def locates(node: ast.expr, known: Set[str]) -> bool:
    """Whether an expression locates the script: path arithmetic reading `__file__` or a located constant (not literals alone)."""
    reads = any(isinstance(n, ast.Name) and (n.id == "__file__" or n.id in known) for n in ast.walk(node))
    return reads and path_arithmetic(node, known)


def table_key(statement: ast.stmt) -> Optional[str]:
    """What a statement calls when it is one row of a table of calls: a bare call of a receiver's method, holding no logic."""
    call = statement.value if isinstance(statement, ast.Expr) else None
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or any(isinstance(n, LOGIC) for n in ast.walk(call)):
        return None
    return ast.dump(call.func)


def table_rows(holder: ast.AST) -> Set[int]:
    """The ids of the statements in a run of two or more consecutive calls of one receiver's one method (`parser.add_argument(...)`
    ...): a TABLE of calls, which keeps its literals' texts in the shape, as a function of calls alone is compared by them (two
    mains adding other options are not one concept for their scaffold alone)."""
    blocks = [block for node in ast.walk(holder) for field in ("body", "orelse", "finalbody")
              for block in [getattr(node, field, None)] if isinstance(block, list)]
    return {id(row) for block in blocks for row in rows_of(block)}


def rows_of(block: List[ast.stmt]) -> List[ast.stmt]:
    """A block's statements that call what a neighbour calls (table_key)."""
    keys = [table_key(statement) for statement in block] + [None]
    return [block[n] for n, key in enumerate(keys[:-1]) if key is not None and key in (keys[n - 1] if n else None, keys[n + 1])]


class Shaper:
    """One def's shape, walked once."""

    def __init__(self, bound: Set[str], tables: Optional[Set[int]] = None) -> None:
        self.bound = bound
        self.tables: Set[int] = tables or set()
        self.in_table = False
        self.order: List[str] = []
        self.literals: List[str] = []

    def name(self, text: str) -> str:
        if text not in self.bound:
            return text
        if text not in self.order:
            self.order.append(text)
        return f"${self.order.index(text)}"

    def literal(self, node: ast.Constant) -> str:
        if self.in_table:
            return repr(node.value)  # a table row's literal is its meaning: its text, no placeholder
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
        if isinstance(node, (ast.Call, ast.Attribute, ast.Subscript, ast.BinOp)) and locates(node, set()):
            yield SCRIPT_PATH, line  # the script's own location, however it is worked out, is one thing
            return
        leaf = self.leaf(node)
        if leaf is not None:
            yield leaf, line
            return
        outer, self.in_table = self.in_table, self.in_table or id(node) in self.tables
        yield type(node).__name__, line
        for child in self.children(node):
            if isinstance(child, str):
                yield child, line
            else:
                yield from self.tokens(child, line)
        self.in_table = outer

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
    shaper = Shaper(bound_names(holder), table_rows(holder))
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


def is_store(statement: ast.stmt, receiver: str) -> bool:
    """`self.x = <a value holding no logic>`: a store into the receiver's own field."""
    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target] if isinstance(statement, ast.AnnAssign) else []
    value = getattr(statement, "value", None)
    return (bool(targets) and value is not None and not any(isinstance(n, LOGIC) for n in ast.walk(value))
            and all(isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == receiver for t in targets))


def is_delegation(statement: ast.stmt) -> bool:
    """`return f(...)` or a bare `f(...)`, the call holding no logic: forwarding to another function."""
    value = statement.value if isinstance(statement, (ast.Return, ast.Expr)) else None
    return isinstance(value, ast.Call) and not any(isinstance(n, LOGIC) for n in ast.walk(value))


def is_wiring(function: FunctionNode) -> bool:
    """A def whose body is one delegation (README: a one-line delegation is no concept; its call alone could still make a
    fragment), or a method whose body only stores values into its receiver's fields (a constructor keeping its collaborators):
    wiring, no concept, so no unit."""
    parameters = function.args.posonlyargs + function.args.args
    body = [statement for statement in function.body if not is_docstring(statement)]
    if len(body) == 1 and is_delegation(body[0]):
        return True
    return bool(parameters) and bool(body) and all(is_store(statement, parameters[0].arg) for statement in body)


def is_sys_path(node: ast.expr) -> bool:
    """`sys.path`, or a slice or item of it."""
    if isinstance(node, ast.Subscript):
        node = node.value
    return isinstance(node, ast.Attribute) and node.attr == "path" and isinstance(node.value, ast.Name) and node.value.id == "sys"


def is_path_edit(statement: ast.stmt) -> bool:
    """A `sys.path` edit in any form: a call of its method (`insert`, `append`), an assignment to it or a slice of it, an `+=`, or
    an `if` holding such edits alone (the not-yet-on-the-path guard)."""
    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call) and isinstance(statement.value.func, ast.Attribute):
        return is_sys_path(statement.value.func.value)
    if isinstance(statement, ast.Assign):
        return all(is_sys_path(target) for target in statement.targets)
    if isinstance(statement, ast.AugAssign):
        return is_sys_path(statement.target)
    if isinstance(statement, ast.If):
        return all(is_path_edit(inner) for inner in statement.body + statement.orelse)
    return False


def is_entry_test(test: ast.expr) -> bool:
    """`__name__ == "__main__"`."""
    return (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name) and test.left.id == "__name__"
            and [type(op) for op in test.ops] == [ast.Eq]
            and [c.value for c in test.comparators if isinstance(c, ast.Constant)] == ["__main__"])


def is_bare_call(statement: ast.stmt) -> bool:
    """A call statement holding no logic but slices (of `sys.argv`)."""
    return (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
            and not any(isinstance(n, LOGIC) and not isinstance(n, ast.Subscript) for n in ast.walk(statement.value)))


def is_entry_guard(statement: ast.stmt) -> bool:
    """`if __name__ == "__main__":` over bare calls alone (`sys.exit(main(sys.argv[1:]))`, `main()`): the script's entry, the
    same line in every script. Any other statement in it makes it logic."""
    return (isinstance(statement, ast.If) and not statement.orelse and is_entry_test(statement.test)
            and all(is_bare_call(inner) for inner in statement.body))


def is_bootstrap(statement: ast.stmt) -> bool:
    """A script's header, no logic: an import, a def or class (units of their own), a `sys.path` edit, the docstring, the entry
    guard."""
    if isinstance(statement, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return True
    return is_path_edit(statement) or is_docstring(statement) or is_entry_guard(statement)


def located_constants(tree: ast.Module) -> Set[int]:
    """The ids of a module's constants that only locate the script (`HERE = os.path.dirname(os.path.abspath(__file__))`, `ROOT =
    Path(__file__).resolve().parents[1]`, `DATA = os.path.join(ROOT, "data")`): header, no logic."""
    known: Set[str] = set()
    found: Set[int] = set()
    for statement in tree.body:
        if (isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name)
                and locates(statement.value, known)):
            known.add(statement.targets[0].id)
            found.add(id(statement))
    return found


def script_unit(path: str, tree: ast.Module) -> Optional[Unit]:
    """A module's own statements as one unit (MODULE): a script's logic written at the top level, its header (and the constants
    locating the script) left out. It holds no def (the defs are units of their own); none when no statement is left."""
    located = located_constants(tree)
    body = [statement for statement in tree.body if not is_bootstrap(statement) and id(statement) not in located]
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
        return ([function_unit(path, name, function) for name, function in defs_of(tree, "") if not is_wiring(function)]
                + ([script] if script else []))
    except (SyntaxError, ValueError, RecursionError) as error:
        raise ValueError(f"{path}: could not read its concept units: {type(error).__name__}: {error}") from None
