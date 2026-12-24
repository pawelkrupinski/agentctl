"""THE PYTHON EXTRACTOR of the general rule core: a Python tool's `ast` read into a `model.Module` -- its names, the
effects it touches (by the dotted name each call or attribute resolves to through the module's imports), the effects
run at import, the module-level state functions write, its stateful, abstract and data types. The import graph is
imports.py's (the quality report's own)."""
from __future__ import annotations

import ast
import dataclasses
import os
from typing import Dict, FrozenSet, List, Optional, Set, Tuple

from ratchets import optional_booleans
from ratchets import thread_locals
from ratchets import pure_calls
from ratchets import python_choices
from ratchets.model import DataType, DispatchHead, Function, Module, Name

# dotted-name prefixes of each effect: `p.` matches what starts with it, `p` that name or its members
EFFECT_NAMES: Dict[str, Tuple[str, ...]] = {
    "process": ("subprocess", "os.system", "os.popen", "os.execv", "os.execvp", "os.execvpe", "os.spawnv", "os.fork",
                "os.kill", "asyncio.create_subprocess_exec", "asyncio.create_subprocess_shell"),
    "env": ("os.environ", "os.getenv", "os.putenv", "os.unsetenv"),
    "clock": ("time.time", "time.time_ns", "time.monotonic", "time.perf_counter", "time.sleep", "time.localtime",
              "time.gmtime", "time.strftime", "datetime.datetime.now", "datetime.datetime.utcnow",
              "datetime.datetime.today", "datetime.date.today"),
    "network": ("urllib.request", "http.client", "socket", "ssl", "requests", "smtplib"),
    "files": ("open", "os.remove", "os.unlink", "os.rename", "os.replace", "os.makedirs", "os.mkdir", "os.listdir",
              "os.walk", "os.scandir", "os.rmdir", "os.chdir", "os.stat", "os.path.exists", "os.path.isfile",
              "os.path.isdir", "os.path.getmtime", "shutil", "tempfile", "glob"),
    "storage": ("sqlite3.connect", "dbm.open", "shelve.open", "pymongo.MongoClient"),
    "random": ("random", "secrets", "uuid.uuid4", "os.urandom"),
    "threads": ("threading", "concurrent.futures", "multiprocessing", "signal"),
    "logging": ("logging",),
}
AT_IMPORT = ("process", "env", "clock", "network", "files", "storage", "random")
MUTATORS = frozenset({"append", "extend", "insert", "remove", "pop", "clear", "update", "setdefault", "add", "discard",
                      "popitem", "sort", "reverse"})
DATA_BASES = frozenset({"NamedTuple", "Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "TypedDict"})
ABSTRACT_BASES = frozenset({"Protocol", "ABC"})
# a `match` case where the parser has one (3.10+; macOS's python3 is 3.9)
DECISIONS: Tuple[type, ...] = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.comprehension,
                              *((ast.match_case,) if hasattr(ast, "match_case") else ()))


# a `match` statement where the parser has one (3.10+)
MATCH: Optional[type] = getattr(ast, "Match", None)


EXCEPTION_SUFFIXES = ("Error", "Exception", "Expired")  # subprocess.CalledProcessError, TimeoutExpired, SubprocessError


def effect_of(dotted: str) -> Optional[str]:
    for kind, prefixes in EFFECT_NAMES.items():
        if any(dotted == p or dotted.startswith(p + ".") for p in prefixes):
            return kind
    return None


def alias_of(node: ast.stmt) -> Dict[str, str]:
    """The local names one import binds -> the dotted names they stand for; a relative import's keep its leading dots
    (`from .b import f`: `.b.f`, `from .. import c`: `..c`), which design_lint resolves against the importing file."""
    if isinstance(node, ast.Import):
        return {(a.asname or a.name).split(".")[0]: a.name if a.asname else a.name.split(".")[0] for a in node.names}
    if isinstance(node, ast.ImportFrom) and (node.module or node.level):
        return {a.asname or a.name: f"{imported_from(node)}{a.name}" for a in node.names}
    return {}


def imported_from(node: ast.ImportFrom) -> str:
    """The dotted prefix of the names a `from` import binds: `a.b.` for `from a.b`, `..b.` for `from ..b`, `.` for `from .`."""
    return "." * node.level + (f"{node.module}." if node.module else "")


def aliases(tree: ast.Module) -> Dict[str, str]:
    """local name -> the dotted name it stands for (`import subprocess as sp`, `from os import environ`)."""
    out: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.stmt):
            out.update(alias_of(node))
    return out


def dotted(node: ast.expr, names: Dict[str, str]) -> Optional[str]:
    parts: List[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    head = names.get(node.id, node.id)
    return ".".join([head, *reversed(parts)])


def chain_tops(nodes: List[ast.AST]) -> List[ast.expr]:
    """Every Name or Attribute that is no other Attribute's object: one per dotted reference."""
    inner: Set[int] = {id(n.value) for n in nodes if isinstance(n, ast.Attribute)}
    return [n for n in nodes if isinstance(n, (ast.Name, ast.Attribute)) and id(n) not in inner]


def effect_at(node: ast.expr, names: Dict[str, str], called: Set[int]) -> Optional[str]:
    """The effect one reference is: a CALL of an effect's name (an exception class's construction is none; a reference alone -- `subprocess.CalledProcessError`
    in an `except`, `subprocess.PIPE` -- runs nothing), or any read of the environment; an imported `open` is not the
    builtin."""
    if isinstance(node, ast.Name) and node.id == "open" and "open" in names:
        return None
    name = dotted(node, names)
    if name and name.rsplit(".", 1)[-1].endswith(EXCEPTION_SUFFIXES):
        return None  # raising `subprocess.CalledProcessError(...)` builds a value, it runs nothing
    kind = effect_of(name) if name else None
    return kind if kind and (id(node) in called or kind == "env") else None


def effects(tree: ast.AST, names: Dict[str, str]) -> Dict[str, int]:
    return effects_of(list(ast.walk(tree)), names)


def effects_of(nodes: List[ast.AST], names: Dict[str, str]) -> Dict[str, int]:
    called: Set[int] = {id(n.func) for n in nodes if isinstance(n, ast.Call) and not pure_calls.pure(dotted(n.func, names) or "", n)}
    out: Dict[str, int] = {}
    for node in chain_tops(nodes):
        kind = effect_at(node, names, called)
        if kind:
            out[kind] = out.get(kind, 0) + 1
    return out


def is_main_guard(node: ast.stmt) -> bool:
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__")


DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)


def import_io(tree: ast.Module, names: Dict[str, str]) -> int:
    """The effects a module's own statements run when it is loaded: none of a def, a class body's methods or the
    `if __name__ == "__main__":` block (the composition root's)."""
    count = 0
    for stmt in tree.body:
        if isinstance(stmt, DEFINITIONS) or is_main_guard(stmt):
            continue
        count += sum(n for kind, n in effects(stmt, names).items() if kind in AT_IMPORT)
    return count


def module_names(tree: ast.Module) -> Set[str]:
    out: Set[str] = set()
    for stmt in tree.body:
        targets: List[ast.expr] = list(stmt.targets) if isinstance(stmt, ast.Assign) else (
            [stmt.target] if isinstance(stmt, (ast.AnnAssign, ast.AugAssign)) else [])
        out.update(t.id for t in targets if isinstance(t, ast.Name))
    return out


def local_names(fn: ast.AST) -> Set[str]:
    """What a function binds itself (its parameters, its assignments): a module name it shadows is not the module's."""
    out: Set[str] = set()
    if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        args = fn.args
        out.update(a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs])
    for n in ast.walk(fn):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            out.add(n.id)
    return out


def write_target(n: ast.AST) -> Optional[ast.expr]:
    """What one node writes in place: a mutator call's object, a stored or deleted subscript's or attribute's."""
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in MUTATORS:
        return n.func.value
    if isinstance(n, (ast.Subscript, ast.Attribute)) and isinstance(n.ctx, (ast.Store, ast.Del)):
        return n.value
    return None


def written(fn: ast.AST, module: Set[str]) -> Set[str]:
    """The module-level names one function writes: rebinds through `global`, or mutates in place."""
    declared = {g for n in ast.walk(fn) if isinstance(n, ast.Global) for g in n.names}
    visible = module - (local_names(fn) - declared)
    targets = (write_target(n) for n in ast.walk(fn))
    return (declared & module) | {t.id for t in targets if isinstance(t, ast.Name) and t.id in visible}


def state(tree: ast.Module) -> Tuple[str, ...]:
    module = module_names(tree)
    out: Set[str] = set()
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out |= written(fn, module)
    return tuple(sorted(out))


def base_names(cls: ast.ClassDef) -> Set[str]:
    out: Set[str] = set()
    for b in [*cls.bases, *(k.value for k in cls.keywords)]:
        name = b.attr if isinstance(b, ast.Attribute) else b.id if isinstance(b, ast.Name) else ""
        out.add("ABC" if name == "ABCMeta" else name)
    return out


def is_dataclass(cls: ast.ClassDef) -> bool:
    for d in cls.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        name = target.attr if isinstance(target, ast.Attribute) else target.id if isinstance(target, ast.Name) else ""
        if name == "dataclass":
            return True
    return bool(base_names(cls) & DATA_BASES)


def methods(cls: ast.ClassDef) -> List[ast.FunctionDef]:
    return [s for s in cls.body if isinstance(s, ast.FunctionDef)]


def non_trivial(fn: ast.FunctionDef) -> bool:
    body = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    return len(body) > 1 or decisions(fn) > 0


def decisions(node: ast.AST) -> int:
    return sum(1 for n in ast.walk(node) if isinstance(n, DECISIONS))


def field_types(cls: ast.ClassDef) -> int:
    """The capitalised names its field annotations hold: the types a data type names."""
    annotations = [s.annotation for s in cls.body if isinstance(s, ast.AnnAssign)]
    return len({n.id for a in annotations for n in ast.walk(a) if isinstance(n, ast.Name) and n.id[:1].isupper()})


def data_type(cls: ast.ClassDef) -> DataType:
    fns = methods(cls)
    return DataType(cls.name, sum(1 for fn in fns if non_trivial(fn)), sum(decisions(fn) for fn in fns), field_types(cls))


def is_stateful(cls: ast.ClassDef) -> bool:
    """Its instances are written after construction: a `self.x =` (or in-place change) outside __init__."""
    for fn in methods(cls):
        if fn.name in ("__init__", "__post_init__", "__new__"):
            continue
        for n in ast.walk(fn):
            if isinstance(n, (ast.Attribute, ast.Subscript)) and isinstance(n.ctx, ast.Store) \
                    and isinstance(n.value, ast.Name) and n.value.id == "self":
                return True
    return False


def classes(tree: ast.Module) -> List[ast.ClassDef]:
    return [s for s in tree.body if isinstance(s, ast.ClassDef)]


def constants(tree: ast.Module) -> List[Name]:
    """The module-level names bound by an assignment (`HOME = ...`): what the split credit reads as moved code."""
    out: List[Name] = []
    for s in tree.body:
        if isinstance(s, (ast.Assign, ast.AnnAssign)):
            targets = s.targets if isinstance(s, ast.Assign) else [s.target]
            out += [Name("constant", t.id, 0, s.lineno) for t in targets if isinstance(t, ast.Name)]
    return out


def names(path: str, tree: ast.Module) -> Tuple[Name, ...]:
    stem = os.path.basename(path)
    out = [Name("module", stem[:-3] if stem.endswith(".py") else stem, 0, 1)]
    for s in tree.body:
        if isinstance(s, ast.ClassDef):
            public = sum(1 for fn in methods(s) if not fn.name.startswith("_"))
            out.append(Name("type", s.name, public, s.lineno))
        elif isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(Name("function", s.name, 0, s.lineno))
    return tuple(out + constants(tree))


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def own_nodes(fn: ast.AST) -> List[ast.AST]:
    """A function's own nodes: its body's, a nested def's or class's left to that one (a lambda's are its own)."""
    out: List[ast.AST] = []
    todo = list(ast.iter_child_nodes(fn))
    while todo:
        node = todo.pop()
        out.append(node)
        if not isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            todo.extend(ast.iter_child_nodes(node))
    return out


def cyclomatic(nodes: List[ast.AST]) -> int:
    """1 + its decisions: each branch, loop, handler, comprehension (and its conditions), and each `and` / `or`."""
    count = 1 + sum(1 for n in nodes if isinstance(n, DECISIONS))
    count += sum(len(n.ifs) for n in nodes if isinstance(n, ast.comprehension))
    return count + sum(len(n.values) - 1 for n in nodes if isinstance(n, ast.BoolOp))


def imported_name(call: ast.Call, names: Dict[str, str]) -> Optional[str]:
    """The dotted name a call goes through when its head is an imported name (`tool_git.Git.here`), else None."""
    head = call.func
    while isinstance(head, ast.Attribute):
        head = head.value
    return dotted(call.func, names) if isinstance(head, ast.Name) and head.id in names else None


def imported_calls(nodes: List[ast.AST], names: Dict[str, str]) -> FrozenSet[str]:
    """The dotted names of the calls made through an import: what an adapter module offers."""
    found = (imported_name(n, names) for n in nodes if isinstance(n, ast.Call))
    return frozenset(name for name in found if name)


def candidates(nodes: List[ast.AST], names: Dict[str, str]) -> Tuple[str, ...]:
    """The effect candidates among `nodes`: each injected effect (`effect:<kind>`) and each call through an import."""
    kinds = [f"effect:{kind}" for kind, n in effects_of(nodes, names).items() for _ in range(n)]
    calls = (imported_name(n, names) for n in nodes if isinstance(n, ast.Call))
    return (*kinds, *sorted(name for name in calls if name and not effect_of(name)))


def walked(trees: List[ast.AST]) -> List[ast.AST]:
    return [n for t in trees for n in ast.walk(t)]


def plain_value(node: ast.AST) -> bool:
    """A value, or a call over values: no operator, comparison, lambda, comprehension or decision (an f-string only formats)."""
    if isinstance(node, (ast.Constant, ast.Name)):
        return True
    if isinstance(node, ast.JoinedStr):
        return not any(isinstance(n, (*DECISIONS, ast.BoolOp, ast.Lambda)) for n in ast.walk(node))
    if isinstance(node, ast.Call):
        return plain_value(node.func) and all(map(plain_value, node.args)) and all(plain_value(k.value) for k in node.keywords)
    if isinstance(node, (ast.Attribute, ast.Await, ast.Starred)):
        return plain_value(node.value)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(map(plain_value, node.elts))
    return False


def straight(body: List[ast.stmt]) -> bool:
    """An arm holding no computation: values and calls over values, a name bound to one, one after another."""
    def plain(stmt: ast.stmt) -> bool:
        if isinstance(stmt, ast.Pass):
            return True
        if isinstance(stmt, (ast.Return, ast.Raise)):
            value = stmt.value if isinstance(stmt, ast.Return) else stmt.exc
            return value is None or plain_value(value)
        if isinstance(stmt, ast.Assign):
            return all(isinstance(t, ast.Name) for t in stmt.targets) and plain_value(stmt.value)
        return isinstance(stmt, ast.Expr) and plain_value(stmt.value)
    return all(map(plain, body))


def call_over_values(node: ast.Call) -> Optional[ast.Call]:
    """The call itself when it is over values and its receiver is no other call's result."""
    head = node.func
    while isinstance(head, ast.Attribute):
        head = head.value
    return node if isinstance(head, ast.Name) and plain_value(node) else None


def decided_call(node: ast.expr, bound: Dict[str, ast.expr], depth: int = 0) -> Optional[ast.Call]:
    """The call a decided value is: a call over values, a name bound to one, a member of one, its negation."""
    if isinstance(node, ast.Call):
        return call_over_values(node)
    inner: Optional[ast.expr] = None
    if isinstance(node, (ast.Attribute, ast.Await)):
        inner = node.value
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = node.operand
    elif isinstance(node, ast.Name):
        inner = bound.get(node.id)
    return decided_call(inner, bound, depth + 1) if inner is not None and depth < 6 else None


def arms_of(stmt: ast.stmt) -> Optional[Tuple[List[List[ast.stmt]], ast.expr, int]]:
    """An `if`'s or an unguarded `match`'s arms, scrutinee and the branches it adds; None for anything else."""
    if isinstance(stmt, ast.If):
        return [stmt.body, stmt.orelse], stmt.test, 1
    cases = getattr(stmt, "cases", None) if MATCH is not None and isinstance(stmt, MATCH) else None
    if cases is None or any(c.guard is not None for c in cases):
        return None
    return [c.body for c in cases], getattr(stmt, "subject"), len(cases)


def head_of(stmt: ast.stmt, bound: Dict[str, ast.expr], names: Dict[str, str]) -> Optional[Tuple[DispatchHead, ast.Call]]:
    """A top-level `if` or `match` on a decided value whose every arm is straight (no guard, no `elif`): a dispatch head."""
    found = arms_of(stmt)
    call = decided_call(found[1], bound) if found else None
    if found is None or call is None or not all(map(straight, found[0])):
        return None
    name = dotted(call.func, names)
    kind = effect_of(name) if name else None
    local = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
    on = f"effect:{kind}" if kind else imported_name(call, names) or f"local:{local}"
    return DispatchHead(on, found[2], tuple(candidates(walked(list(arm)), names) for arm in found[0])), call


def dispatch_heads(fn: ast.AST, names: Dict[str, str]) -> Tuple[DispatchHead, ...]:
    """A function's dispatch heads among its top-level statements, each with the effect candidates since the previous one."""
    bound: Dict[str, ast.expr] = {}
    heads: List[DispatchHead] = []
    since: List[ast.AST] = []
    for stmt in getattr(fn, "body", []):
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            bound[stmt.targets[0].id] = stmt.value
        found = head_of(stmt, bound, names)
        if found:
            head, call = found
            heads.append(DispatchHead(head.call, head.branches, head.arms, candidates(since + walked([call]), names)))
            since = []
        else:
            since += walked([stmt])
    return tuple(heads)


CACHES = ("functools.lru_cache", "functools.cache")


def cached(tree: ast.Module, names: Dict[str, str]) -> Tuple[str, ...]:
    """Its top-level functions under a `functools.lru_cache` / `cache` decorator (bare or called: `@lru_cache(maxsize=None)`)."""
    def caches(decorator: ast.expr) -> bool:
        name = dotted(decorator.func if isinstance(decorator, ast.Call) else decorator, names)
        return name in CACHES
    return tuple(fn.name for fn in tree.body if isinstance(fn, FUNCTIONS) and any(map(caches, fn.decorator_list)))


def references(tree: ast.Module, names: Dict[str, str]) -> FrozenSet[Tuple[str, str]]:
    """(module, name) of each dotted name read through an import, at every prefix (`a.b.f`: (a, b), (a.b, f)) -- which
    prefix is the module splits.py tells by matching it to a file."""
    out: Set[Tuple[str, str]] = set()
    for node in chain_tops(list(ast.walk(tree))):
        head = node
        while isinstance(head, ast.Attribute):
            head = head.value
        name = dotted(node, names) if isinstance(head, ast.Name) and head.id in names else None
        parts = name.split(".") if name else []
        out.update((".".join(parts[:i]), parts[i]) for i in range(1, len(parts)))
    return frozenset(out)


def call_candidates(call: ast.Call, names: Dict[str, str], scopes: Tuple[str, ...], owner: str) -> Tuple[str, ...]:
    """The qualified names a call not through an import may resolve to among the module's functions, nearest first: a
    bare `f()` the defs nested in its enclosing defs, then the module's (a class body is no scope); a `self.m()` /
    `cls.m()` its class's method; `C.m()` a top-level class's. None for any other call."""
    head = call.func
    if isinstance(head, ast.Name) and head.id not in names:
        return (*(f"{scope}.{head.id}" for scope in reversed(scopes)), head.id)
    if not (isinstance(head, ast.Attribute) and isinstance(head.value, ast.Name)) or head.value.id in names:
        return ()
    receiver = owner if head.value.id in ("self", "cls") and owner else head.value.id
    return (f"{receiver}.{head.attr}",)


def local_call_candidates(nodes: List[ast.AST], names: Dict[str, str], scopes: Tuple[str, ...],
                          owner: str) -> List[Tuple[str, ...]]:
    """Each call that may name a function of the module, as `call_candidates` resolves it."""
    return [call_candidates(n, names, scopes, owner) for n in nodes if isinstance(n, ast.Call)]


def functions(tree: ast.Module, names: Dict[str, str]) -> Tuple[Function, ...]:
    """Every def, qualified by the classes and defs holding it, with the module's functions it calls resolved."""
    out: List[Tuple[Function, List[Tuple[str, ...]]]] = []

    def visit(node: ast.AST, prefix: str, scopes: Tuple[str, ...], owner: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, FUNCTIONS):
                own = own_nodes(child)
                calling = [*own, *python_choices.handed_calls(own, names, dotted)]
                name = prefix + child.name
                out.append((Function(name, child.lineno, effects_of(own, names), imported_calls(calling, names),
                                     cyclomatic(own), dispatch_heads(child, names),
                                     choices=python_choices.Reader(names, candidates, plain_value, dotted).choices(own)),
                            local_call_candidates(calling, names, (*scopes, name), owner)))
                visit(child, f"{name}.", (*scopes, name), owner)
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.", scopes, prefix + child.name)
            elif not isinstance(child, ast.expr):
                visit(child, prefix, scopes, owner)

    visit(tree, "", (), "")
    defined = {f.name for f, _ in out}
    return tuple(dataclasses.replace(f, local_calls=frozenset(
        found for found in (next((c for c in options if c in defined), None) for options in calls) if found))
        for f, calls in out)


def module(path: str, tree: ast.Module, imports: FrozenSet[str]) -> Module:
    local = aliases(tree)
    types = classes(tree)
    plain = [c for c in types if not is_dataclass(c)]
    return Module(
        language="py", path=path, package=os.path.dirname(path), names=names(path, tree),
        effects=effects(tree, local), import_io=import_io(tree, local), state=state(tree),
        stateful_types=tuple(c.name for c in plain if is_stateful(c)),
        abstract_types=sum(1 for c in plain if base_names(c) & ABSTRACT_BASES),
        data_types=tuple(data_type(c) for c in types if is_dataclass(c)), imports=imports,
        optional_booleans=optional_booleans.python_count(tree), thread_locals=thread_locals.python_count(tree),
        functions=functions(tree, local), references=references(tree, local), cached=cached(tree, local))

