"""THE DESIGN LINT, for Python and JS/TS (CLAUDE.md, "Design rules": Dependency Inversion; the injected clock; no
stateful singletons; a tool's `main()` / a page's `init()` is its composition root):

  effect     a module touching an INJECTED effect (model.INJECTED) directly that no `adapter` row of the design rules
             table names for that effect: it should receive it (a clock, a runner, the settings, tool_files' Files,
             tool_state's stores, tool_http's Http). The clock, a process and the environment are one `effect <file>`
             row, its value how many of the three; files, storage and the network an `effect <file>:<kind>` row each,
             its value how many direct uses -- so a module migrated as it is visited falls use by use, and a new use
             of one outside its adapter fails
  state      a module whose functions write its module-level names (a stateful singleton): hold the state in an object
             the root creates and passes on (web JS: the one page-state object `init()` makes)
  import-io  effects run when the module is LOADED, outside any function and the main guard: module-level code does no
             IO, the root does

  mixed      a FUNCTION that both performs an effect -- an injected one directly (model.INJECTED), a call into an
             adapter module (`tool_git.Git.here()`, a resolved import of one), or a call to a function of its own
             module that does either, followed transitively (the owner, 2026-12-11: IO tucked into a same-file helper
             is still reached) -- and decides: its cyclomatic
             complexity at the `mixed-cyclomatic` limit or past it (3: a loop holding a branch, two branches), less the
             branches that only DISPATCH on a pure decision's result (`counted`, below; the owner, 2026-12-04). Outside
             the adapter modules, whose functions ARE the leaves; and not a composition root (`main`, a page's
             `init`), which wires the adapters. Split it: the decision up (pure, the adapter its parameter), the IO
             down. A bare call to a function a `js` adapter defines as a page global (a classic script the pages load:
             network.js, clock.js, ...) is a call into that adapter, in `mixed`, its dispatch heads and `import-io` alike,
             unless a parameter or a local declaration of the name shadows it. A row `mixed <file>:<function>`, its value the decisions it counts
             (the owner, 2026-11-27: "move side effects to leaves, with fake implementations for testing")

Each is a row per module (its count) or function, frozen in test/resources/design-baseline.tsv: what is there today
may only fall."""
from __future__ import annotations

import dataclasses
from typing import Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

from model import INJECTED, INJECTED_BY_KIND, INJECTED_BY_USE, DispatchHead, Function, Module
from rules_table import Rules

Row = Tuple[str, str, float]
COMPOSITION_ROOTS = ("main", "init")


def rows(modules: Iterable[Module], rules: Rules) -> List[Row]:
    out: List[Row] = []
    found = list(modules)
    shared = global_adapters(found, rules)
    for m in found:
        out += effect_rows(m, rules)
        if m.state:
            out.append(("state", m.path, len(m.state)))
        loaded = m.import_io + sum(n for name, n in m.global_calls_at_load.items() if name in shared)
        if loaded:
            out.append(("import-io", m.path, loaded))
        out += mixed_rows(m, rules, shared)
    return out


def global_adapters(modules: Iterable[Module], rules: Rules) -> Dict[str, str]:
    """The functions an adapter module defines as page globals (a classic script the pages load, so every other script calls
    them by their bare names): name -> the adapter's path. A bare call to one is a call into that adapter."""
    return {name: m.path for m in modules if is_adapter(m, rules) for name in m.globals}


def through_globals(f: Function, shared: Mapping[str, str]) -> Function:
    """`f` with its bare calls of adapter globals read as calls into those adapters, in its calls and its dispatch heads: a head
    on one decides on an effect, and an arm calling one holds that effect. A free name that is no adapter's is as before."""
    if not shared:
        return f
    def effect(candidate: str) -> str:
        return shared.get(candidate[len("global:"):], candidate) if candidate.startswith("global:") else candidate
    def local(call: str) -> str:
        return call.replace("global:", "local:", 1) if call.startswith("global:") else call
    heads = tuple(DispatchHead(local(effect(h.call)), h.branches,
                               tuple(tuple(effect(c) for c in arm if not effect(c).startswith("global:")) for arm in h.arms),
                               tuple(effect(c) for c in h.before if not effect(c).startswith("global:"))) for h in f.dispatch)
    return dataclasses.replace(f, calls=f.calls | frozenset(shared[n] for n in f.global_calls if n in shared), dispatch=heads)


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
    """`scripts/lib/tool_git.py` -> `scripts.lib.tool_git`: a module path and an import's dotted name compared alike."""
    stem = path.rsplit(".", 1)[0] if "/" in path or path.endswith((".py", ".js", ".ts")) else path
    return stem.replace("/", ".")


def into_adapter(call: str, adapters: FrozenSet[str]) -> bool:
    """Whether a call's dotted name (or resolved path) starts with an adapter module's name: its whole dotted path, or
    its trailing segments (`tool_git` for scripts/lib/tool_git.py, imported from beside it)."""
    parts = dotted_module(call).split(".")
    prefixes = {".".join(parts[:n]) for n in range(1, len(parts) + 1)}
    return any(a == p or a.endswith("." + p) for a in adapters for p in prefixes)


def effectful(f: Function, adapters: FrozenSet[str]) -> bool:
    """Whether its own body performs an effect: an injected one, or a call into an adapter module."""
    return any(f.effects.get(kind) for kind in INJECTED) or any(into_adapter(c, adapters) for c in f.calls)


def reaching_effects(functions: Sequence[Function], adapters: FrozenSet[str]) -> FrozenSet[str]:
    """The functions of one module performing an effect themselves or through the module's functions they call,
    transitively (a cycle reached once): a decision over a same-file IO helper still reaches its IO (the owner,
    2026-12-11; the Scala measure follows calls alike)."""
    callers: Dict[str, List[str]] = {}
    for f in functions:
        for callee in f.local_calls:
            callers.setdefault(callee, []).append(f.name)
    found = {f.name for f in functions if effectful(f, adapters)}
    todo = list(found)
    while todo:
        for caller in callers.get(todo.pop(), []):
            if caller not in found:
                found.add(caller)
                todo.append(caller)
    return frozenset(found)


def counted(f: Function, adapters: FrozenSet[str], effectful_locals: FrozenSet[str]) -> int:
    """Its decisions that count: its cyclomatic complexity less the branches of each head that only DISPATCHES on a pure
    decision's result (the owner, 2026-12-04) -- its decided call no effect (an injected one, an adapter's, or a function of
    its own module reaching one: `effectful_locals`), at most one effect in each arm, and no effect since an earlier head
    (IO interleaved between decisions). Inline deciding, guards and fat arms are no head at all."""
    def is_effect(candidate: str) -> bool:
        if candidate.startswith("local:"):
            return candidate[len("local:"):] in effectful_locals
        return candidate.startswith("effect:") or into_adapter(candidate, adapters)

    def dispatches(index: int, head: DispatchHead) -> bool:
        return (not is_effect(head.call) and all(sum(map(is_effect, arm)) <= 1 for arm in head.arms)
                and not (index and any(map(is_effect, head.before))))
    return f.cyclomatic - sum(h.branches for i, h in enumerate(f.dispatch) if dispatches(i, h))


def adapter_names(rules: Rules, language: str) -> FrozenSet[str]:
    return frozenset(dotted_module(module) for lang, module in rules.adapters if lang == language)


def is_adapter(m: Module, rules: Rules) -> bool:
    return any(language == m.language and module == m.path for language, module in rules.adapters)


def mixed_rows(m: Module, rules: Rules, shared: Optional[Mapping[str, str]] = None) -> List[Row]:
    """The functions of `m` mixing an effect with decisions (`mixed`, above); none in an adapter module."""
    if is_adapter(m, rules):
        return []
    adapters = adapter_names(rules, m.language)
    limit = rules.limit("mixed-cyclomatic")
    found: Dict[str, int] = {}
    functions = [through_globals(f, shared or {}) for f in m.functions]
    reaching = reaching_effects(functions, adapters)
    effectful_locals = frozenset(name.rsplit(".", 1)[-1] for name in reaching)
    for f in functions:
        decisions = counted(f, adapters, effectful_locals)
        if f.name not in COMPOSITION_ROOTS and decisions >= limit and f.name in reaching:
            key = f"{m.path}:{f.name}"
            found[key] = max(found.get(key, 0), decisions)
    return [("mixed", key, n) for key, n in sorted(found.items())]
