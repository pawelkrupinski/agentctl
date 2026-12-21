"""THE PYTHON EXTRACTOR of the family measure (families.py): every class of Python sources, read from the stdlib `ast`, as a
families.TypeDef.

An ABSTRACTION is a `Protocol` or ABC (named among a class's bases, or `metaclass=ABCMeta`), or -- by the dialect's spellings -- a
class declaring an ABSTRACT MEMBER: a method decorated `@abstractmethod`, one whose body is `...` or `raise NotImplementedError`,
or an annotation with no value in a Protocol or ABC. A class REACHES an abstraction by its bases; by the STRUCTURAL dialect a
concrete class also implements a Protocol it never names when it defines every def the Protocol declares and its source can
SEE the Protocol (the same source, or one importing the Protocol's). A member is a test one in a self-test (`is_test`): a fake
there copying the logic of a production member is drift.

Each class's helpers are its defs, its LOGIC its branches (`if`, a ternary, `match` and its cases, `try` and its handlers),
loops (`for`, `while`, a comprehension) and computations (an operator, a comparison, a boolean run); the dialect says whether a
plain unary operator, an annotation (`int | None`) and a column count. Its methods past a limit are py_functions' measures.

The two dialects are the two ways the measure was first written: SPELLED (abstract by spelling, closed shapes no root, helpers
without dunders, places) and STRUCTURAL (Protocols implemented unnamed, every def a helper, lines)."""
from __future__ import annotations

import ast
import bisect
import io
import re
import token
import tokenize
from dataclasses import dataclass, replace
from typing import FrozenSet, Iterator, List, Mapping, NamedTuple, Sequence, Set, Tuple, Union

from ratchets import families, py_functions
from ratchets.families import MemberDef, OverLimit, Place, TypeDef

Def = Union[ast.FunctionDef, ast.AsyncFunctionDef]
DefNode = (ast.FunctionDef, ast.AsyncFunctionDef)
ABSTRACT_BASES = frozenset({"Protocol", "ABC"})
CLOSED_BASES = frozenset({"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "NamedTuple", "TypedDict"})
SKIPPED_BASES = frozenset({"object", "Generic", "Protocol", "ABC", "NamedTuple", "TypedDict", "Enum", "Exception"})
LOGIC = (ast.If, ast.IfExp, ast.Match, ast.match_case, ast.Try, ast.ExceptHandler, ast.For, ast.AsyncFor, ast.While,
         ast.comprehension, ast.BinOp, ast.BoolOp, ast.Compare, ast.AugAssign)
ANNOTATIONS = ("annotation", "returns")  # the fields of a node that are types, never logic
SKIPPED_TOKENS = {token.NL, token.NEWLINE, token.INDENT, token.DEDENT, token.COMMENT, token.ENCODING, token.ENDMARKER}
FSTRING_START = getattr(token, "FSTRING_START", -1)
FSTRING_END = getattr(token, "FSTRING_END", -2)
MEASURES = {"cognitive": "cognitive", "cyclomatic": "cyclomatic", "method-lines": "lines"}


@dataclass(frozen=True)
class Dialect:
    structural_protocols: bool  # a concrete class defining a visible Protocol's every def implements it unnamed
    abstract_spellings: bool    # `...`, NotImplementedError and valueless annotations make abstract members; a Protocol counts those only
    closed_shapes: bool         # `@final`, an Enum, a NamedTuple and a TypedDict are no family's root
    helper_dunders: bool        # a dunder method is a helper
    helper_docstrings: bool     # a helper's body tokens begin at its docstring
    logic_places: bool          # logic is where its token starts (line and column), not its line
    logic_in_annotations: bool  # an annotation's operators (`int | None`) are logic
    plain_unary_logic: bool     # `-x` and `~x` are logic, not only `not x`
    nested_over_limit: bool     # a def nested in a method, past a limit, is the class's finding
    qualified_through_defs: bool  # a class in a function is `outer.Class`
    dataclass_wraps_only: bool  # fields wrap only in a dataclass (and a Protocol's valueless annotations)
    scoped_parents: bool        # a base is the class of that name in scope, or the one its source imports by name; none else
    test_pattern: str           # the paths of self-tests (a regular expression searched in the path): their classes are test members


SPELLED = Dialect(structural_protocols=False, abstract_spellings=True, closed_shapes=True, helper_dunders=False,
                  helper_docstrings=False, logic_places=True, logic_in_annotations=True, plain_unary_logic=False,
                  nested_over_limit=False, qualified_through_defs=False, dataclass_wraps_only=True,
                  scoped_parents=True, test_pattern=r"(^|/)test_[^/]*$|_test\.py$|_harness\.py$")
STRUCTURAL = Dialect(structural_protocols=True, abstract_spellings=False, closed_shapes=False, helper_dunders=True,
                     helper_docstrings=True, logic_places=False, logic_in_annotations=False, plain_unary_logic=True,
                     nested_over_limit=True, qualified_through_defs=True, dataclass_wraps_only=False,
                     scoped_parents=False, test_pattern=r"(^|/)test_[^/]*$|_test\.py$")


def is_production(path: str, dialect: Dialect) -> bool:
    return re.search(dialect.test_pattern, path) is None


def written(node: ast.expr) -> str:
    """A base or annotation's name as written, its arguments dropped (`Store` of `Store[K]`, `a.B`); "" for anything else."""
    if isinstance(node, ast.Subscript):
        return written(node.value)
    if isinstance(node, ast.Attribute):
        inner = written(node.value)
        return f"{inner}.{node.attr}" if inner else ""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.split("[")[0].strip()
    return node.id if isinstance(node, ast.Name) else ""


def simple(name: str) -> str:
    return name.split(".")[-1]


def annotation_names(node: ast.AST) -> List[str]:
    """Every name an annotation mentions (`Optional[Files]`: Optional, Files; a string annotation is parsed)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return annotation_names(ast.parse(node.value, mode="eval").body)
        except SyntaxError:
            return []
    return [w for n in ast.walk(node) if isinstance(n, (ast.Name, ast.Attribute)) for w in [written(n)] if w]


# ---- tokens ---------------------------------------------------------------------------------------------------------

def whole_fstrings(source: str) -> Iterator[tokenize.TokenInfo]:
    """The source's tokens, an f-string one STRING token whatever the interpreter (from 3.12 the tokenizer splits it into parts,
    which would make the clone counts depend on the python that measures)."""
    lines = source.splitlines(keepends=True)
    opened: List[Tuple[int, int]] = []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == FSTRING_START:
            opened.append(tok.start)
        elif tok.type == FSTRING_END:
            first = opened.pop()
            if not opened:
                yield tokenize.TokenInfo(token.STRING, text_between(lines, first, tok.end), first, tok.end, "")
        elif not opened:
            yield tok


def text_between(lines: Sequence[str], start: Tuple[int, int], end: Tuple[int, int]) -> str:
    """The source text from (row, column) `start` to `end`, rows counted from 1."""
    if start[0] == end[0]:
        return lines[start[0] - 1][start[1]:end[1]]
    return lines[start[0] - 1][start[1]:] + "".join(lines[start[0]:end[0] - 1]) + lines[end[0] - 1][:end[1]]


def opens_import(tok: tokenize.TokenInfo) -> bool:
    return tok.type == token.NAME and tok.string in ("import", "from") and tok.line.lstrip().startswith(tok.string)


def tokens_of(source: str) -> List[Tuple[str, int, int, int]]:
    """The source's code tokens (text, line, column, end column), layout and comments and the lines of `import` / `from` left out."""
    try:
        found = [tok for tok in whole_fstrings(source) if tok.type not in SKIPPED_TOKENS]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return []
    import_lines = {tok.start[0] for tok in found if opens_import(tok)}
    return [(tok.string, tok.start[0], tok.start[1], tok.end[1] if tok.end[0] == tok.start[0] else tok.start[1] + 1)
            for tok in found if tok.start[0] not in import_lines]


# ---- logic ---------------------------------------------------------------------------------------------------------

def is_logic(node: ast.AST, dialect: Dialect) -> bool:
    if isinstance(node, LOGIC):
        return True
    if isinstance(node, ast.UnaryOp):
        return dialect.plain_unary_logic or isinstance(node.op, ast.Not)
    return False


def read_children(node: ast.AST, dialect: Dialect) -> Iterator[ast.AST]:
    """A node's children, its annotations left out unless the dialect reads them."""
    for name, value in ast.iter_fields(node):
        if name not in ANNOTATIONS or dialect.logic_in_annotations:
            yield from (c for c in (value if isinstance(value, list) else [value]) if isinstance(c, ast.AST))


def logic_nodes(node: ast.AST, dialect: Dialect) -> Iterator[ast.AST]:
    """The nodes of logic under `node`, its annotations left out unless the dialect reads them."""
    if is_logic(node, dialect):
        yield node
    for child in read_children(node, dialect):
        yield from logic_nodes(child, dialect)


def after(node: ast.AST) -> Place:
    """Where a node ends: the token after it is the operator (or `if`) that follows it."""
    return node.end_lineno or 0, node.end_col_offset or 0


def anchor(node: ast.AST) -> Place:
    """Where the token making a node logic starts, or after: where the node starts, or after the operand its operator follows."""
    if isinstance(node, (ast.BinOp, ast.Compare)):
        return after(node.left)
    if isinstance(node, ast.BoolOp):
        return after(node.values[0])
    if isinstance(node, ast.AugAssign):
        return after(node.target)
    if isinstance(node, ast.IfExp):
        return after(node.body)
    if isinstance(node, ast.comprehension):
        return node.target.lineno, node.target.col_offset
    if isinstance(node, ast.match_case):
        return node.pattern.lineno, node.pattern.col_offset
    return int(getattr(node, "lineno", 0)), int(getattr(node, "col_offset", 0))


def line_of(node: ast.AST) -> int:
    """The line the logic is on: a comprehension at its target, a match case at its pattern."""
    return anchor(node)[0] if isinstance(node, (ast.comprehension, ast.match_case)) else int(getattr(node, "lineno", 0))


def logic_places(nodes: Sequence[ast.AST], starts: Sequence[Place]) -> Tuple[Place, ...]:
    """Each logic node as the place where its token starts: the first token of the source at or after the node's anchor."""
    at = (bisect.bisect_left(starts, anchor(n)) for n in nodes)
    return tuple(sorted({starts[i] for i in at if i < len(starts)}))


# ---- abstractions ---------------------------------------------------------------------------------------------------

def decorated(node: ast.AST, name: str) -> bool:
    return isinstance(node, DefNode) and any(simple(written(d)) == name for d in node.decorator_list)


def declares_abstract_base(node: ast.ClassDef) -> bool:
    if any(simple(written(b)) in ABSTRACT_BASES for b in node.bases):
        return True
    return any(k.arg == "metaclass" and simple(written(k.value)) == "ABCMeta" for k in node.keywords)


def body_without_docstring(body: Sequence[ast.stmt]) -> Sequence[ast.stmt]:
    first = body[0] if body else None
    docstring = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
    return body[1:] if docstring else body


def declares_by_body(node: Def) -> bool:
    """A body of `...` or `raise NotImplementedError` (a docstring alone is a Protocol's declaration)."""
    body = body_without_docstring(node.body)
    if len(body) != 1:
        return not body
    only = body[0]
    if isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant) and only.value.value is Ellipsis:
        return True
    return isinstance(only, ast.Raise) and only.exc is not None and "NotImplementedError" in ast.unparse(only.exc)


def is_abstract_method(node: ast.AST, dialect: Dialect) -> bool:
    if not isinstance(node, DefNode):
        return False
    return decorated(node, "abstractmethod") or (dialect.abstract_spellings and declares_by_body(node))


def abstract_annotations(node: ast.ClassDef) -> List[ast.AnnAssign]:
    """The class-level annotations with no value of a Protocol or ABC: its abstract attributes."""
    if not declares_abstract_base(node):
        return []
    return [s for s in node.body if isinstance(s, ast.AnnAssign) and s.value is None]


def is_protocol(node: ast.ClassDef) -> bool:
    return any(simple(written(b)) == "Protocol" for b in node.bases)


def abstract_member_count(node: ast.ClassDef, defs: Sequence[Def], dialect: Dialect) -> int:
    """A Protocol's every def (structural), else the abstract methods and, by the spellings, the valueless annotations."""
    if dialect.structural_protocols and is_protocol(node):
        return len(defs)
    count = sum(1 for d in defs if is_abstract_method(d, dialect))
    return count + (len(abstract_annotations(node)) if dialect.abstract_spellings else 0)


def is_abstract(node: ast.ClassDef, members: int) -> bool:
    return declares_abstract_base(node) or members > 0 or any(decorated(d, "abstractmethod") for d in node.body)


def is_closed(node: ast.ClassDef) -> bool:
    """`@final`, or a data shape (an Enum, NamedTuple, TypedDict): no family grows under it."""
    return decorated_class(node, "final") or any(simple(written(b)) in CLOSED_BASES for b in node.bases)


def decorated_class(node: ast.ClassDef, name: str) -> bool:
    return any(simple(written(d.func if isinstance(d, ast.Call) else d)) == name for d in node.decorator_list)


# ---- one class ------------------------------------------------------------------------------------------------------

def declared_names(node: ast.ClassDef, defs: Sequence[Def]) -> FrozenSet[str]:
    names = {d.name for d in defs}
    names |= {s.target.id for s in node.body if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)}
    names |= {t.id for s in node.body if isinstance(s, ast.Assign) for t in s.targets if isinstance(t, ast.Name)}
    return frozenset(names)


def init_annotations(defs: Sequence[Def]) -> List[ast.expr]:
    """The annotations of the `__init__` parameters."""
    init = next((d for d in defs if d.name == "__init__"), None)
    params = init.args.posonlyargs + init.args.args + init.args.kwonlyargs if init else []
    return [a.annotation for a in params if a.annotation]


def field_annotations(node: ast.ClassDef, dialect: Dialect) -> List[ast.expr]:
    """The annotations of the class's fields: a dataclass's and a Protocol's, or every annotated field of the structural dialect."""
    fields = [s for s in node.body if isinstance(s, ast.AnnAssign)]
    if dialect.dataclass_wraps_only:
        fields = [s for s in fields if decorated_class(node, "dataclass") or s in abstract_annotations(node)]
    return [s.annotation for s in fields]


def wrapped_names(node: ast.ClassDef, defs: Sequence[Def], dialect: Dialect) -> Tuple[str, ...]:
    """The types the class holds, as written: its `__init__` parameters' annotations and its fields'; the spelled dialect reads the
    one name each, the structural one every name an annotation mentions."""
    annotations = init_annotations(defs) + field_annotations(node, dialect)
    names = ([written(a) for a in annotations] if dialect.dataclass_wraps_only
             else [w for a in annotations for w in annotation_names(a)])
    return tuple(n for n in names if n)


def bases_written(node: ast.ClassDef, dialect: Dialect) -> Tuple[str, ...]:
    """The bases as written (the typing and abstraction markers left out by the structural dialect)."""
    names = [written(b) for b in node.bases]
    return tuple(n for n in names if n and not (dialect.structural_protocols and simple(n) in SKIPPED_BASES))


class Source(NamedTuple):
    path: str
    text: str
    tree: ast.AST
    production: bool
    imports: Set[str]  # the paths of the sources this one imports


class Read(NamedTuple):
    """One class as read, its written names not yet resolved, and a Protocol's defs (what implementing it takes)."""
    type: TypeDef
    protocol_defs: FrozenSet[str]


class SourceReader:
    """One source's classes: its tokens, its functions' measures and the dialect."""

    def __init__(self, source: Source, limits: Mapping[str, float], dialect: Dialect) -> None:
        self.source = source
        self.limits = limits
        self.dialect = dialect
        self.lines = source.text.split("\n")
        self.tokens = tokens_of(source.text)
        self.starts = sorted((t[1], t[2]) for t in self.tokens)
        self.measured = py_functions.functions(source.tree)

    def over_limit(self, qualified: str, own: Set[str]) -> Tuple[OverLimit, ...]:
        out: List[OverLimit] = []
        for f in self.measured:
            rest = f.name[len(qualified) + 1:] if f.name.startswith(qualified + ".") else ""
            if self.dialect.nested_over_limit:
                owned = rest.split(".")[0] in own
            else:
                owned = bool(rest) and "." not in rest
            if owned:
                out += [OverLimit(rest, f.line, f"{kind} {getattr(f, attribute)}") for kind, attribute in MEASURES.items()
                        if getattr(f, attribute) > self.limits[kind]]
        return tuple(out)

    def body_tokens(self, d: Def) -> Tuple[str, ...]:
        body = d.body if self.dialect.helper_docstrings else (body_without_docstring(d.body) or d.body)
        first, last = body[0].lineno if body else d.lineno, d.end_lineno or d.lineno
        return tuple(t[0] for t in self.tokens if first <= t[1] <= last)

    def helper(self, d: Def) -> MemberDef:
        return MemberDef(d.name, d.lineno, d.end_lineno or d.lineno, self.body_tokens(d))

    def helpers(self, defs: Sequence[Def]) -> Tuple[MemberDef, ...]:
        return tuple(self.helper(d) for d in defs if self.dialect.helper_dunders or not d.name.startswith("__"))

    def logic_of(self, node: ast.ClassDef) -> Tuple[Tuple[int, ...], Tuple[Place, ...]]:
        """The lines holding logic, and the places its tokens start at (none for a dialect that reads lines)."""
        logic = list(logic_nodes(node, self.dialect))
        places = logic_places(logic, self.starts) if self.dialect.logic_places else ()
        return tuple(sorted({line_of(n) for n in logic})), places

    def read(self, node: ast.ClassDef, qualified: str) -> Read:
        dialect = self.dialect
        defs = [d for d in node.body if isinstance(d, DefNode)]
        members = abstract_member_count(node, defs, dialect)
        lines, places = self.logic_of(node)
        built = TypeDef(
            id=f"{self.source.path}:{qualified}", name=node.name, path=self.source.path,
            start=min([node.lineno] + [d.lineno for d in node.decorator_list]), end=node.end_lineno or node.lineno,
            abstract=is_abstract(node, members), production=self.source.production, abstract_members=members,
            open=not (dialect.closed_shapes and is_closed(node)), declared=declared_names(node, defs),
            helpers=self.helpers(defs), over_limit=self.over_limit(qualified, {d.name for d in defs}), defs=len(defs),
            logic_lines=lines, logic_places=places, written=bases_written(node, dialect),
            written_wraps=wrapped_names(node, defs, dialect))
        protocol = dialect.structural_protocols and is_protocol(node)
        return Read(built, frozenset(d.name for d in defs) if protocol else frozenset())

    def classes(self, node: ast.AST, prefix: str = "") -> List[Read]:
        """Every class under `node`, at any depth, qualified (`Outer.Inner`; through a def, `outer.Class`, when the dialect says)."""
        out: List[Read] = []
        for child in statements(node):
            if isinstance(child, ast.ClassDef):
                out.append(self.read(child, prefix + child.name))
                out += self.classes(child, f"{prefix}{child.name}.")
            elif isinstance(child, DefNode) and self.dialect.qualified_through_defs:
                out += self.classes(child, f"{prefix}{child.name}.")
            else:
                out += self.classes(child, prefix)
        return out


def statements(node: ast.AST) -> Iterator[ast.stmt]:
    """The statements directly under a node (its body, else branches, handlers' and cases' bodies), or, for a def's body of the
    other dialect, the nodes holding a class: where a class can be defined, every expression left unread."""
    for name in ("body", "orelse", "finalbody", "handlers", "cases"):
        for child in getattr(node, name, None) or []:
            if isinstance(child, ast.stmt):
                yield child
            elif isinstance(child, (ast.ExceptHandler, ast.match_case)):
                yield from child.body


# ---- resolving ------------------------------------------------------------------------------------------------------

def structural(types: List[TypeDef], protocols: Sequence[Read], edges: Mapping[str, Set[str]]) -> List[TypeDef]:
    """Each concrete class given every Protocol it implements by its defs alone, in a source that sees the Protocol."""
    def implements(t: TypeDef, p: Read) -> bool:
        sees = t.path == p.type.path or p.type.path in edges.get(t.path, set())
        return not t.abstract and p.type.id not in t.parents and sees and p.protocol_defs <= t.declared
    return [replace(t, parents=t.parents + tuple(p.type.id for p in protocols if implements(t, p))) for t in types]


def imported_by_name(tree: ast.AST) -> Dict[str, str]:
    """What a module imports by name: `Sender` of `from wallet import Sender` is `wallet`; `wallet` of `import wallet` too."""
    out: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.update({a.asname or a.name: node.module for a in node.names})
        elif isinstance(node, ast.Import):
            out.update({a.asname or a.name: a.name for a in node.names})
    return out


def module_of(path: str) -> str:
    base = path.rsplit("/", 1)[-1]
    return base[:-3] if base.endswith(".py") else base


class ScopedResolver:
    """Where a written base resolves among the classes: in its own file (innermost scope first), else through the file's imports
    (`from m import X`, `import m` then `m.X`, a module named by its file's stem). An ambiguous or external name
    (unittest.TestCase) is no edge."""

    def __init__(self, types: Sequence[TypeDef], imports: Mapping[str, Mapping[str, str]]) -> None:
        self.imports = imports
        self.by_file: Dict[Tuple[str, str], List[TypeDef]] = {}
        self.by_module: Dict[Tuple[str, str], List[TypeDef]] = {}
        for t in types:
            qualified = t.id.split(":", 1)[1]
            self.by_file.setdefault((t.path, qualified), []).append(t)
            if "." not in qualified:
                self.by_module.setdefault((module_of(t.path), t.name), []).append(t)

    def resolve(self, name: str, origin: TypeDef, visible: FrozenSet[str]) -> Optional[str]:
        scope = tuple(origin.id.split(":", 1)[1].split("."))[:-1]
        for depth in range(len(scope), -1, -1):
            local = self.by_file.get((origin.path, ".".join(scope[:depth] + (name,))), [])
            if len(local) == 1:
                return local[0].id
        head, _, rest = name.partition(".")
        imported = self.imports.get(origin.path, {})
        if head not in imported or (rest and "." in rest):
            return None
        return self.only((imported[head].split(".")[-1], rest or head))

    def only(self, key: Tuple[str, str]) -> Optional[str]:
        found = self.by_module.get(key, [])
        return found[0].id if len(found) == 1 else None


def resolved(reads: Sequence[Read], edges: Mapping[str, Set[str]], dialect: Dialect,
             imports: Mapping[str, Mapping[str, str]]) -> List[TypeDef]:
    """The types with their written bases and wrapped types resolved to ids (a name imported from a source this one imports
    found there), then each concrete class structurally implementing a Protocol its source sees given it as a parent."""
    scoped = (lambda types: ScopedResolver(types, imports).resolve) if dialect.scoped_parents else None
    types = families.resolved([r.type for r in reads], lambda path: frozenset(edges.get(path, set())), scoped)
    return structural(types, [r for r in reads if r.protocol_defs], edges)


def types_of(sources: Sequence[Source], edges: Mapping[str, Set[str]], limits: Mapping[str, float], dialect: Dialect) -> List[TypeDef]:
    """Every class of the sources, resolved."""
    reads: List[Read] = []
    for source in sorted(sources, key=lambda s: s.path):
        reads += SourceReader(source, limits, dialect).classes(source.tree)
    return resolved(reads, edges, dialect, {s.path: imported_by_name(s.tree) for s in sources})


def measure(sources: Sequence[Source], edges: Mapping[str, Set[str]], limits: Mapping[str, float], dialect: Dialect,
            rules: families.Rules = families.Rules()) -> List[families.Health]:
    """Every family of the sources, measured."""
    types = types_of(sources, edges, limits, dialect)
    tokens = {s.path: tokens_of(s.text) for s in sources} if dialect.logic_places else {s.path: line_tokens(s.text) for s in sources}
    return families.measure(types, tokens, rules)


def line_tokens(text: str) -> List[Tuple[str, int]]:
    """The source's tokens with their lines alone: the clone groups then know lines, not columns."""
    return [(t[0], t[1]) for t in tokens_of(text)]
