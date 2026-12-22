"""THE LANGUAGE-AGNOSTIC MODEL the general rule core reads: every language's extractor
(python_facts.py from `ast`, a JS/TS facts extractor from the JS/TS parsers, scala_names.py from the Scala
sources) turns a source file into one `Module`, and every rule (naming.py, collaborators.py, packages.py,
design_lint.py) reads only these -- so a rule is written once, for every language."""
from __future__ import annotations

import dataclasses
from typing import Dict, FrozenSet, Tuple

# The effects an extractor names: what reads or changes the world (the repository's \"Fan-out counts only COLLABORATORS\" guideline: the
# clock, environment, files, network, database, randomness, threads, logging, a process). The INJECTED ones -- the
# clock, a process, the environment and (the owner, 2026-11-27) files, storage (a database, a key-value store) and the
# network -- only an `adapter` row's module may touch directly; every other module receives them (design_lint.py).
EFFECTS = ("clock", "process", "env", "network", "files", "storage", "random", "threads", "logging", "dom")
INJECTED_BY_KIND = ("clock", "process", "env")        # one `effect <file>` row: how many of these it touches
INJECTED_BY_USE = ("files", "storage", "network")     # an `effect <file>:<kind>` row each: how many direct uses
INJECTED = INJECTED_BY_KIND + INJECTED_BY_USE


@dataclasses.dataclass(frozen=True)
class Name:
    kind: str          # "type", "module", "function" or (Python) "constant": a module-level name bound once
    name: str
    public_defs: int   # a type's public methods (the action-name rule reads it); 0 otherwise
    line: int


@dataclasses.dataclass(frozen=True)
class DataType:
    """A data type (a dataclass, NamedTuple, Enum; a Scala case class or object of constants): its non-trivial methods,
    its decisions and the types its fields name -- the data guard's inputs."""
    name: str
    methods: int
    decisions: int
    field_types: int


@dataclasses.dataclass(frozen=True)
class DispatchHead:
    """An `if`, `switch` or `match` dispatching on a DECIDED value (the `mixed` rule leaves its branches uncounted; the
    owner, 2026-12-04): the call it dispatches on ('' a local name, else the dotted name or module it goes through, or
    `effect:<kind>`), the branches it adds to the cyclomatic complexity, each arm's EFFECT CANDIDATES (`effect:<kind>`,
    or a call through an import: the lint tells an adapter's) and those made since the previous head, up to this one's
    decision."""
    call: str
    branches: int
    arms: Tuple[Tuple[str, ...], ...]
    before: Tuple[str, ...] = ()


# What a `Choice` is (the `mixed` rule's reading of it, the owner, 2026-12-22):
VALUE = "value"                  # a value choice (`a if c else b`, `c ? a : b`, `and` / `or`): no decision when no operand reaches an effect
LOOP = "loop"                    # a `for` over a value whose body is one call on the loop variable: no decision when the value reaches no effect
HIGHER_ORDER = "higher-order"    # `map` / `filter` / `any` / `.some(...)`...: the loop and condition it stands for, when its function reaches an effect
CHOICE_KINDS = (VALUE, LOOP, HIGHER_ORDER)


@dataclasses.dataclass(frozen=True)
class Choice:
    """A decision the `mixed` rule reads by its operands' effects: a VALUE choice or a single-call LOOP leaves its `branches`
    uncounted when none of `candidates` is an effect, a HIGHER_ORDER call adds its `branches` (what the loop and condition it
    replaces would count) when one is. `candidates` as a DispatchHead's arms: `effect:<kind>`, a call through an import (the
    lint tells an adapter's), `local:<name>` (a function of its own module: the lint asks whether it reaches an effect),
    `global:<name>` (JS: a free bare call) or `call:<module>#<name>` (JS: a measured module's function)."""
    kind: str
    branches: int
    candidates: Tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Function:
    """One function or method (nested ones apart, lambdas and anonymous callbacks folded into the function holding
    them): the effects its own body performs directly, the same-file functions it calls, the calls it makes through an
    import (a dotted name for Python, `tool_git.Git.here`; a resolved module path for JS/TS) and its cyclomatic
    complexity -- the `mixed` rule's inputs."""
    name: str                        # qualified: `Class.method`, `outer.inner`
    line: int
    effects: Dict[str, int] = dataclasses.field(default_factory=lambda: {})  # kind -> occurrences in its own body
    calls: FrozenSet[str] = frozenset()
    cyclomatic: int = 1
    # its top-level dispatch heads, in source order: the `mixed` rule's uncounted branches
    dispatch: Tuple[DispatchHead, ...] = ()
    # the functions of its own module it calls (qualified, as `name` is): the `mixed` rule follows them (the owner, 2026-12-11)
    local_calls: FrozenSet[str] = frozenset()
    global_calls: FrozenSet[str] = frozenset()  # JS: the free names it calls bare (a classic-script adapter's global may be one)
    # JS: `<module>#<name>` of each measured module's function it calls through an import (the `mixed` rule follows them)
    import_calls: FrozenSet[str] = frozenset()
    # its value choices, single-call loops and higher-order calls (`Choice`): the `mixed` rule reads each by its operands' effects
    choices: Tuple[Choice, ...] = ()


@dataclasses.dataclass(frozen=True)
class Module:
    language: str                    # "scala", "py", "js", "swift" or "kotlin"
    path: str                        # relative to the checkout
    package: str                     # its package: a Scala package, a Python or JS directory
    names: Tuple[Name, ...] = ()
    effects: Dict[str, int] = dataclasses.field(default_factory=lambda: {})  # kind -> occurrences, anywhere in the module
    import_io: int = 0               # effects run when the module is loaded, outside any function or main guard
    state: Tuple[str, ...] = ()      # module-level names written after load (a stateful singleton)
    stateful_types: Tuple[str, ...] = ()  # types whose instances are written after construction
    abstract_types: int = 0          # Protocol / ABC / interface types it declares
    data_types: Tuple[DataType, ...] = ()
    imports: FrozenSet[str] = frozenset()  # the measured modules (paths) it uses
    optional_booleans: int = 0       # three-state booleans (`Option[Boolean]`, `bool | None`, `boolean | null`, `Bool?`, `Boolean?`): optional_booleans.py
    thread_locals: int = 0           # `threading.local` / `contextvars.ContextVar` uses (Python only): thread_locals.py
    new: bool = False                # added by the ranges checked (the action-name rule warns on new ones only)
    functions: Tuple[Function, ...] = ()  # every function's own effects, calls and decisions (the `mixed` rule)
    # (imported module, name) of every name it reads through an import: the module a dotted import name (Python:
    # each prefix of `a.b.f`, matched to a file by splits.py) or a resolved path (JS/TS) -- the split credit's evidence
    references: FrozenSet[Tuple[str, str]] = frozenset()
    globals: Tuple[str, ...] = ()    # JS classic script: the top-level functions every page script calls by their bare names
    global_calls_at_load: Dict[str, int] = dataclasses.field(default_factory=lambda: {})  # JS: free names called as it loads
    # Python: its top-level functions under a `functools.lru_cache` / `cache` decorator (module state when one reaches an effect)
    cached: Tuple[str, ...] = ()
