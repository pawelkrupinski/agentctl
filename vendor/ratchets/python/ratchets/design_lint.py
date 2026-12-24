"""THE DESIGN LINT, for Python and JS/TS (the repository's \"Design rules\" guideline: Dependency Inversion; the injected clock; no
stateful singletons; a tool's `main()` / a page's `init()` is its composition root):

  effect     a module touching an INJECTED effect (model.INJECTED) directly that no `adapter` row of the design rules
             table names for that effect: it should receive it (a clock, a runner, the settings, tool_files' Files,
             tool_state's stores, tool_http's Http). The clock, a process and the environment are one `effect <file>`
             row, its value how many of the three; files, storage and the network an `effect <file>:<kind>` row each,
             its value how many direct uses -- so a module migrated as it is visited falls use by use, and a new use
             of one outside its adapter fails
  state      a module whose functions write its module-level names (a stateful singleton): hold the state in an object
             the root creates and passes on (web JS: the one page-state object `init()` makes). A module-level
             `functools.lru_cache` / `cache` on a function reaching an effect counts too (it keeps what the IO answered for
             every later caller); one on a pure function is free (the owner, 2026-12-22)
  import-io  effects run when the module is LOADED, outside any function and the main guard: module-level code does no
             IO, the root does

  mixed      a FUNCTION that both performs an effect -- an injected one directly (model.INJECTED), a call into an
             adapter module (`tool_git.Git.here()`, a resolved import of one), or a call to a function of its own
             module that does either, followed transitively (the owner, 2026-12-11: IO tucked into a same-file helper
             is still reached), or a call of ANOTHER measured module's function that does (the owner, 2026-12-19: a
             helper moved to another file no longer hides its IO; Python too, 2026-12-22): a bare call of a JS classic
             script's global; a JS call through an import naming the function; a Python call through an import of a
             measured file, in any of five forms -- `from a.b import f; f()`, `import a.b; a.b.f()`, `from a import b;
             b.f()`, `from .b import f; f()`, `from . import b; b.f()` (relative imports climb one directory per extra
             dot) -- followed transitively through measured modules only, a cycle reached once (`reaching`); a call into
             the standard library, a third-party package or an unmeasured file stays opaque. A dispatch head on an
             import's call is still judged by its module, an adapter's or not -- and decides: its cyclomatic
             complexity at the `mixed-cyclomatic` limit or past it (3: a loop holding a branch, two branches), less the
             helper moved to another file no longer hides its IO): a bare call of a classic script's global, or a call
             through an import naming the function (`reaching`; a dispatch head on an import's call is still judged
             by its module, an adapter's or not) -- and decides: its cyclomatic
             complexity at the `mixed-cyclomatic` limit or past it (3: a loop holding a branch, two branches), less the
             branches that only DISPATCH on a pure decision's result (`counted`, below; the owner, 2026-12-04). Outside
             the adapter modules, whose functions ARE the leaves; and not a composition root (`main`, a page's
             `init`), which wires the adapters. Split it: the decision up (pure, the adapter its parameter), the IO
             down. A bare call to a function a `js` adapter defines as a page global (a classic script the pages load:
             network.js, clock.js, ...) is a call into that adapter, in `mixed`, its dispatch heads and `import-io` alike,
             unless a parameter or a local declaration of the name shadows it. A row `mixed <file>:<function>`, its value the decisions it counts
             (the owner, 2026-11-27: "move side effects to leaves, with fake implementations for testing").
             Its CHOICES move the count (model.Choice; the owner, 2026-12-22): a value choice (`a if c else b`, `c ? a : b`,
             `and` / `or` / `??`) none of whose operands reaches an effect is no decision; a `for` whose body is ONE call on
             the loop variable, over a value reaching no effect, is none (Python and JS; Scala's `for ... do` still counts:
             the owner's 2026-12-17 rule); and `map` / `filter` / `any` / `all` (JS `.map` / `.filter` / `.find` / `.some` /
             `.every` / `.forEach`; Swift and Kotlin closures alike) handed a function reaching an effect count the loop and
             condition they stand for -- a decision on IO inside a higher-order call is a decision. Python reads the lazy
             spellings too (python_choices.py): `itertools.starmap` as `map`, a function handed through
             `functools.partial(f, ...)` as `f` (and called, for reach), a `map` handed straight to `any` / `all` / `next`
             as its loop, and a `filter` over values reaching an effect (`filter(None, map(read, xs))`) as its loop and
             condition, so each scores as the `for ... if` it replaces

Each is a row per module (its count) or function, frozen in design-baseline.tsv: what is there today
may only fall."""
from __future__ import annotations

import dataclasses
import os
from typing import Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from ratchets.model import HIGHER_ORDER, INJECTED, INJECTED_BY_KIND, INJECTED_BY_USE, LOOP, VALUE, DispatchHead, Function, Module
from ratchets.rules_table import Rules

Row = Tuple[str, str, float]
COMPOSITION_ROOTS = ("main", "init")


def rows(modules: Iterable[Module], rules: Rules) -> List[Row]:
    out: List[Row] = []
    found = list(modules)
    shared = global_adapters(found, rules)
    reach = reaching_through_imports(found, rules, shared)
    reaching_globals = frozenset(name for m in found for name in m.globals if (m.path, name) in reach)
    for m in found:
        out += effect_rows(m, rules)
        state = len(m.state) + len(cached_io(m, reach))
        if state:
            out.append(("state", m.path, state))
        loaded = m.import_io + sum(n for name, n in m.global_calls_at_load.items() if name in shared)
        if loaded:
            out.append(("import-io", m.path, loaded))
        out += mixed_rows(m, rules, shared, reach, reaching_globals)
    return out


def global_adapters(modules: Iterable[Module], rules: Rules) -> Dict[str, str]:
    """The functions an adapter module defines as page globals (a classic script the pages load, so every other script calls
    them by their bare names): name -> the adapter's path. A bare call to one is a call into that adapter."""
    return {name: m.path for m in modules if is_adapter(m, rules) for name in m.globals}


def through_globals(f: Function, shared: Mapping[str, str], reaching_globals: FrozenSet[str] = frozenset()) -> Function:
    """`f` with its bare calls of adapter globals read as calls into those adapters, in its calls and its dispatch heads: a head
    on one decides on an effect, and an arm calling one holds that effect; so does a call of another file's global that
    reaches one (`reaching_globals`, a `reach:` candidate). A free name that is neither is as before."""
    if not shared and not reaching_globals:
        return f
    def effects(candidates: Iterable[str]) -> Tuple[str, ...]:
        resolved = (resolved_global(c, shared, reaching_globals) for c in candidates)
        return tuple(c for c in resolved if not c.startswith("global:"))
    def head_call(call: str) -> str:
        resolved = resolved_global(call, shared, reaching_globals)
        return resolved.replace("global:", "local:", 1) if resolved.startswith("global:") else resolved
    heads = tuple(DispatchHead(head_call(h.call), h.branches, tuple(effects(arm) for arm in h.arms), effects(h.before))
                  for h in f.dispatch)
    choices = tuple(dataclasses.replace(c, candidates=effects(c.candidates)) for c in f.choices)
    return dataclasses.replace(f, calls=f.calls | frozenset(shared[n] for n in f.global_calls if n in shared), dispatch=heads,
                               choices=choices)


def through_imports(f: Function, reach: Reach) -> Function:
    """`f` with each `call:<module>#<name>` of its choices read: `reach:` when that measured module's function reaches an effect,
    dropped when it does not."""
    def resolved(candidate: str) -> Tuple[str, ...]:
        if not candidate.startswith("call:"):
            return (candidate,)
        module, _, name = candidate[len("call:"):].rpartition("#")
        return (f"reach:{module}#{name}",) if (module, name) in reach else ()
    if not any(c.startswith("call:") for choice in f.choices for c in choice.candidates):
        return f
    return dataclasses.replace(f, choices=tuple(dataclasses.replace(c, candidates=tuple(r for x in c.candidates for r in resolved(x)))
                                                for c in f.choices))


def through_python_imports(m: Module, f: Function, reach: Reach) -> Function:
    """`f` (of the Python module `m`) with each call of its choices through an import (a dotted name) read `reach:` when the
    measured function it names (`imported_function`) reaches an effect; any other stays as it was, judged by its module (an
    adapter's call is an effect)."""
    def resolved(candidate: str) -> str:
        found = [f"reach:{p}#{n}" for p, n in imported_function(m, candidate) if (p, n) in reach] if ":" not in candidate else []
        return found[0] if found else candidate
    if m.language != "py":
        return f
    return dataclasses.replace(f, choices=tuple(dataclasses.replace(c, candidates=tuple(map(resolved, c.candidates)))
                                                for c in f.choices))


def resolved_global(candidate: str, shared: Mapping[str, str], reaching_globals: FrozenSet[str]) -> str:
    """A `global:<name>` effect candidate read: the adapter defining it, `reach:<name>` for another file's global reaching an
    effect, else as it was (any other candidate too)."""
    name = candidate[len("global:"):]
    if not candidate.startswith("global:"):
        return candidate
    return shared[name] if name in shared else f"reach:{name}" if name in reaching_globals else candidate


def effect_rows(m: Module, rules: Rules) -> List[Row]:
    """The injected effects it touches outside its adapter rows."""
    allowed = rules.adapter_effects(m.language, m.path)
    direct = {kind: n for kind, n in m.effects.items() if n and kind not in allowed}
    touched = [kind for kind in INJECTED_BY_KIND if kind in direct]
    out: List[Row] = []
    if touched:  # how many of the three it touches, not how often: one more call is no new dependency
        out.append(("effect", m.path, len(touched)))
    out += [("effect", f"{m.path}:{kind}", direct[kind]) for kind in INJECTED_BY_USE if kind in direct]
    return out


def dotted_module(path: str) -> str:
    """`lib/tool_git.py` -> `scripts.lib.tool_git`: a module path and an import's dotted name compared alike."""
    stem = path.rsplit(".", 1)[0] if "/" in path or path.endswith((".py", ".js", ".ts")) else path
    return stem.replace("/", ".")


def into_adapter(call: str, adapters: FrozenSet[str]) -> bool:
    """Whether a call's dotted name (or resolved path) starts with an adapter module's name: its whole dotted path, or
    its trailing segments (`tool_git` for lib/tool_git.py, imported from beside it)."""
    parts = dotted_module(call).split(".")
    prefixes = {".".join(parts[:n]) for n in range(1, len(parts) + 1)}
    return any(a == p or a.endswith("." + p) for a in adapters for p in prefixes)


def effectful(f: Function, adapters: FrozenSet[str]) -> bool:
    """Whether its own body performs an effect: an injected one, or a call into an adapter module."""
    return any(f.effects.get(kind) for kind in INJECTED) or any(into_adapter(c, adapters) for c in f.calls)


Reach = FrozenSet[Tuple[str, str]]  # (module path, function name): the functions reaching an effect


def reaching(modules: Sequence[Module], rules: Rules, shared: Optional[Mapping[str, str]] = None) -> Reach:
    """The functions performing an effect themselves or through the functions they call, transitively (a cycle reached
    once): those of their own module (a decision over a same-file IO helper still reaches its IO: the owner, 2026-12-11; the
    Scala measure follows calls alike), another classic script's globals they call bare, and the functions they call
    through a JS import (the owner, 2026-12-19: moved to another file, the IO is still reached). A Python call through an
    import is followed by `reaching_through_imports`, the reach `rows` judges by; this one is a module's own reach (`own_reach`)."""
    return reached(modules, rules, shared, False)


def reaching_through_imports(modules: Sequence[Module], rules: Rules, shared: Optional[Mapping[str, str]] = None) -> Reach:
    """`reaching`, a Python call through an import of a measured file followed too (the owner, 2026-12-22: Python's `mixed` and the
    cache's `state` reading follow it as JS's do), transitively and through measured modules only, in five forms:
    `from a.b import f; f()`, `import a.b; a.b.f()`, `from a import b; b.f()`, `from .b import f; f()`, `from . import b; b.f()`
    (`imported_function`). A call into the standard library, a third-party package or an unmeasured file follows nothing."""
    return reached(modules, rules, shared, True)


def reached(modules: Sequence[Module], rules: Rules, shared: Optional[Mapping[str, str]], follow_imports: bool) -> Reach:
    owner = global_owners(modules)
    callers: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}
    found: Set[Tuple[str, str]] = set()
    for m in modules:
        adapters = adapter_names(rules, m.language)
        for f in m.functions:
            if effectful(through_globals(f, shared or {}), adapters):
                found.add((m.path, f.name))
            for callee in callees(m.path, f, owner) + followed_imports(m, f, follow_imports):
                callers.setdefault(callee, []).append((m.path, f.name))
    return closure(found, callers)


def global_owners(modules: Iterable[Module]) -> Dict[str, str]:
    """Each classic script's global -> the file defining it (the first file, should two define one)."""
    owner: Dict[str, str] = {}
    for m in modules:
        for name in m.globals:
            owner.setdefault(name, m.path)
    return owner


def callees(path: str, f: Function, owner: Mapping[str, str]) -> List[Tuple[str, str]]:
    """The functions `f` (of the module `m`) calls: its own module's, other files' globals, those named by its imports (a JS
    `import_calls` row)."""
    return ([(path, c) for c in f.local_calls] + [(owner[n], n) for n in f.global_calls if n in owner]
            + [(c.rsplit("#", 1)[0], c.rsplit("#", 1)[1]) for c in f.import_calls])


def followed_imports(m: Module, f: Function, follow: bool) -> List[Tuple[str, str]]:
    """The measured functions the Python calls of `f` go through an import to (none unless `follow`)."""
    return [found for call in f.calls for found in imported_function(m, call)] if follow else []


def imported_function(m: Module, call: str) -> List[Tuple[str, str]]:
    """The measured function a Python call through an import names, among the files `m` imports: `a.b.f` is `f` of the one
    imported file `a/b.py` (`a.b.C.m`: `C.m` of it); a relative call, every file it may name (`relative_functions`). None for a
    call into the standard library or anything unmeasured."""
    if m.language != "py":
        return []
    if call.startswith("."):
        return relative_functions(m.path, call)
    parts = call.split(".")
    for cut in range(len(parts) - 1, 0, -1):
        wanted = ".".join(parts[:cut])
        found = [p for p in m.imports if dotted_module(p) == wanted or dotted_module(p).endswith("." + wanted)]
        if len(found) == 1:
            return [(found[0], ".".join(parts[cut:]))]
    return []


def relative_functions(importer: str, call: str) -> List[Tuple[str, str]]:
    """Each (file, function) a relative import's call may name: its leading dots climb from the importer's directory (`.b.f`:
    beside it, `..b.f` one up), and each split of the rest into a module and a function is a candidate (`.b.C.m`: `C.m` of
    `b.py` or of `b/__init__.py`, `m` of `b/C.py`, ...; `.f`: `f` of the package's `__init__.py`). Only a measured file's
    function can reach an effect, so the candidates naming no measured file follow nothing."""
    level = len(call) - len(call.lstrip("."))
    base = os.path.dirname(importer)
    for _ in range(level - 1):
        base = os.path.dirname(base)
    parts = call[level:].split(".")
    out: List[Tuple[str, str]] = [(os.path.join(base, "__init__.py"), ".".join(parts))]
    for cut in range(1, len(parts)):
        module, name = os.path.join(base, *parts[:cut]), ".".join(parts[cut:])
        out += [(module + ".py", name), (os.path.join(module, "__init__.py"), name)]
    return out


def closure(found: Set[Tuple[str, str]], callers: Mapping[Tuple[str, str], List[Tuple[str, str]]]) -> Reach:
    """`found` and every function calling one of them, transitively."""
    todo = list(found)
    while todo:
        for caller in callers.get(todo.pop(), []):
            if caller not in found:
                found.add(caller)
                todo.append(caller)
    return frozenset(found)


def cached_io(m: Module, reach: Reach) -> Tuple[str, ...]:
    """Its functions under a module-level `functools` cache that reach an effect: the cache holds what the IO answered once, for
    every later caller -- module state like a written global (the owner, 2026-12-22). A cache on a pure function is free."""
    return tuple(name for name in m.cached if (m.path, name) in reach)


def counted(f: Function, adapters: FrozenSet[str], effectful_locals: FrozenSet[str]) -> int:
    """Its decisions that count: its cyclomatic complexity less the branches of each head that only DISPATCHES on a pure
    decision's result (the owner, 2026-12-04) -- its decided call no effect (an injected one, an adapter's, or a function of
    its own module reaching one: `effectful_locals`), at most one effect in each arm, and no effect since an earlier head
    (IO interleaved between decisions). Inline deciding, guards and fat arms are no head at all. Its CHOICES (model.Choice,
    the owner, 2026-12-22) move it too: a value choice or a single-call loop none of whose operands reaches an effect is no
    decision; a higher-order call whose function reaches one counts the loop and condition it stands for."""
    def is_effect(candidate: str) -> bool:
        if candidate.startswith("local:"):
            return candidate[len("local:"):] in effectful_locals
        return candidate.startswith(("effect:", "reach:")) or into_adapter(candidate, adapters)

    def dispatches(index: int, head: DispatchHead) -> bool:
        return (not is_effect(head.call) and all(sum(map(is_effect, arm)) <= 1 for arm in head.arms)
                and not (index and any(map(is_effect, head.before))))
    reaching = [any(map(is_effect, c.candidates)) for c in f.choices]
    free = sum(c.branches for c, reaches in zip(f.choices, reaching) if c.kind in (VALUE, LOOP) and not reaches)
    hidden = sum(c.branches for c, reaches in zip(f.choices, reaching) if c.kind == HIGHER_ORDER and reaches)
    return f.cyclomatic - sum(h.branches for i, h in enumerate(f.dispatch) if dispatches(i, h)) - free + hidden


def adapter_names(rules: Rules, language: str) -> FrozenSet[str]:
    return frozenset(dotted_module(module) for lang, module in rules.adapters if lang == language)


def is_adapter(m: Module, rules: Rules) -> bool:
    return any(language == m.language and module == m.path for language, module in rules.adapters)


def own_reach(m: Module, rules: Rules, shared: Optional[Mapping[str, str]], reach: Optional[Reach]) -> FrozenSet[str]:
    """The functions of `m` among those reaching an effect (`reach`; by default as `m`'s own functions reach one)."""
    return frozenset(name for path, name in (reaching([m], rules, shared) if reach is None else reach) if path == m.path)


def judged(m: Module, shared: Mapping[str, str], reaching_globals: FrozenSet[str], reach: Optional[Reach]) -> List[Function]:
    """`m`'s functions as the `mixed` rule reads them: their calls of adapters' globals and measured modules' functions resolved
    (none of the latter reaches an effect when `reach`, over every module measured, is not given)."""
    return [through_python_imports(m, through_imports(through_globals(f, shared, reaching_globals), reach or frozenset()),
                                   reach or frozenset()) for f in m.functions]


def mixed_rows(m: Module, rules: Rules, shared: Optional[Mapping[str, str]] = None, reach: Optional[Reach] = None,
               reaching_globals: FrozenSet[str] = frozenset()) -> List[Row]:
    """The functions of `m` mixing an effect with decisions (`mixed`, above); none in an adapter module. `reach` is the
    functions reaching an effect over every module measured (`reaching`; by default `m`'s own), `reaching_globals` the
    classic scripts' globals among them."""
    if is_adapter(m, rules):
        return []
    adapters = adapter_names(rules, m.language)
    limit = rules.limit("mixed-cyclomatic")
    found: Dict[str, int] = {}
    own = own_reach(m, rules, shared, reach)
    effectful_locals = frozenset(name.split("(")[0].rsplit(".", 1)[-1] for name in own)  # an overload's `(labels)` dropped: a call reaches the union
    for f in judged(m, shared or {}, reaching_globals, reach):
        decisions = counted(f, adapters, effectful_locals)
        if f.name not in COMPOSITION_ROOTS and decisions >= limit and f.name in own:
            key = f"{m.path}:{f.name}"
            found[key] = max(found.get(key, 0), decisions)
    return [("mixed", key, n) for key, n in sorted(found.items())]
