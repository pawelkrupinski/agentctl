"""THE WORDS AND ROWS BEHIND A PYTHON OR JS/TS FAMILY'S SCORE (families.py; ratchets.quality.FamilyReport's twin, so the three languages
read alike): the ratchet's rows, the ranked report a consumer's family-report prints, the `family` lines its ratchet-explain
reads, the line a refused push prints per family past the limit, and the families KEPT ON PURPOSE -- dated rows of the consumer's
exceptions table (`family<TAB><root id><TAB><added><TAB><role>: <why><TAB><limit: its score>`; the table's own check judges the
rows), whose rows the ratchet leaves to that table while the family stays within the row's limit."""
from __future__ import annotations

import sys
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple, Type

from ratchets import families
from ratchets.families import COMPONENTS, KINDS, Health, Limits, TypeDef, limits_of
from ratchets.seams.tool_files import Files
from ratchets.table_text import data_cells

__all__ = ["COMPONENTS", "KINDS", "Health", "Limits", "limits_of"]  # what a quality report reads beside the rows

Row = Tuple[str, str, float]
CONTRIBUTORS = 3


def component(kind: str) -> str:
    """A component's name as a reader says it (`family-concepts` is "concepts")."""
    return kind[len("family-"):] if kind.startswith("family-") else kind


def label(t: TypeDef) -> str:
    """A member as a reader names it: its name, an anonymous one by what it implements."""
    return t.name or f"{{{' & '.join(t.written)}}}@{t.path.split('/')[-1]}:{t.start}"


def rows(healths: Sequence[Health], limits: Limits) -> List[Row]:
    """The limit rows, then EVERY measured family (2026-12-15: all frozen, as Scala's are): its score, and each smell component
    with a value."""
    out: List[Row] = [("limit", "family", float(limits.score))] + [("limit", k, 0.0) for k in families.COMPONENTS]
    for h in sorted(families.ranked(healths, limits), key=lambda h: h.family.root.id):
        out.append(("family", h.family.root.id, float(h.score())))
        out += [(kind, h.family.root.id, float(n)) for kind, n in h.components() if n > 0]
    return out


def shares(h: Health) -> List[Tuple[TypeDef, int]]:
    """Each smell point a member takes: 2 a clone, concept or bypass it is in, 1 a method past a limit, 3 a shape it copies as a
    fake."""
    return [(m, 2) for c in h.clones for m in c.members] + [(m, 2) for c in h.concepts for m in c.members] + \
        [(m, 2) for m in h.bypassing] + [(m, 1) for m, _ in h.over_limit] + [(m, 3) for d in h.drifting for m in d.fakes]


def contributors(h: Health) -> List[Tuple[TypeDef, int]]:
    """Each member's smell points, the highest first."""
    points: Dict[str, int] = {}
    by_id: Dict[str, TypeDef] = {}
    for m, p in shares(h):
        points[m.id] = points.get(m.id, 0) + p
        by_id[m.id] = m
    return sorted(((by_id[i], p) for i, p in points.items()), key=lambda mp: (-mp[1], mp[0].path, mp[0].start))


def why_clones(h: Health) -> str:
    return _headline(f"{len(h.clones)} clones holding logic among {h.judged} judged members",
                     lambda c: f"{c.tokens} tokens x{len(c.members)}", sorted(h.clones, key=lambda c: (-len(c.members), -c.tokens))[:2])


def why_concepts(h: Health) -> str:
    return _headline(f"{len(h.concepts)} helpers repeated across members",
                     lambda c: f"{c.name} x{len(c.members)}", sorted(h.concepts, key=lambda c: (-len(c.members), c.name))[:4])


def _headline(count: str, show: Callable[[Any], str], largest: Sequence[Any]) -> str:
    return f"{count} (" + ", ".join(show(item) for item in largest) + ")"


def why_bypass(h: Health) -> str:
    return f"{len(h.bypassing)} of {len(h.wrapping)} wrapping members bypass " + " / ".join(b.name for b in h.forwarding)


def why_over_limit(h: Health) -> str:
    return f"{len(h.over_limit)} methods past a limit (" + ", ".join(f"{label(m)}.{o.name} {o.what}" for m, o in h.over_limit[:2]) + ")"


def fakes_of(d: families.Drift) -> str:
    return "/".join(label(f) for f in d.fakes)


def why_drift(h: Health) -> str:
    return f"{len(h.drifting)} shapes a fake re-implements (" + ", ".join(f"{d.shape} in {fakes_of(d)}" for d in h.drifting[:2]) + ")"


WHY: Dict[str, Callable[[Health], str]] = {"family-clones": why_clones, "family-concepts": why_concepts, "family-bypass": why_bypass,
                                           "family-over-limit": why_over_limit, "family-drift": why_drift}


def why(h: Health) -> str:
    """Why the dominant component scores: the shapes behind it, briefly."""
    dominant = h.dominant()
    return WHY[dominant](h) if dominant else "no smell"


def top(h: Health) -> str:
    return ", ".join(f"{label(m)} {m.where} ({p})" for m, p in contributors(h)[:CONTRIBUTORS])


def past_lines(healths: Sequence[Health], limits: Limits) -> List[str]:
    """One line for each family past the score limit: its rows, dominant component, why, and the members to fix first."""
    out: List[str] = []
    for h in families.past(healths, limits):
        shown = ", ".join([f"family {h.score()}"] + [f"{k} {v}" for k, v in h.components() if v > 0])
        dominant = h.dominant()
        out.append(f"family {h.family.root.id} past {limits.score} (rows: {shown}): "
                   f"{component(dominant) + ': ' + why(h) if dominant else 'no smell'}; fix first: {top(h)}")
    return out


def report(healths: Sequence[Health], limits: Limits, language: str, shown: int = 10) -> List[str]:
    """The top families with their components (a consumer's family-report)."""
    ranked = families.ranked(healths, limits)
    out = ["", f"## Families of implementations ({language})", "",
           f"{len(ranked)} families of {limits.minimum}+ members ({limits.minimum_cloned}+ when two share a clone); "
           f"{len(families.past(healths, limits))} past the score limit {limits.score}.",
           "Smell = 3 x drift + 2 x (clones + concepts) + over-limit, each a count of DISTINCT shapes holding logic;",
           "score = round(100 x smell / max(judged, 10) + 20 x bypassing / wrapping), judged = the members less the scenario-data stubs.",
           "", "| family | score | smell | members (judged/prod/scenario) | clones | concepts | bypass | over-limit | drift | dominant | why | top members |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for h in ranked[:shown]:
        c = dict(h.components())
        dominant = h.dominant()
        out.append(f"| `{h.family.root.id}` | {h.score()} | {h.smell()} | {h.members} ({h.judged}/{h.production}/{h.scenario}) | "
                   f"{c['family-clones']} | {c['family-concepts']} | {c['family-bypass']} | {c['family-over-limit']} | "
                   f"{c['family-drift']} | {component(dominant) if dominant else '-'} | {why(h)} | "
                   + ", ".join(f"{label(m)} {p}" for m, p in contributors(h)[:CONTRIBUTORS]) + " |")
    return out


def kind_of(t: TypeDef) -> str:
    return "production" if t.production else "test, scenario data" if t.scenario else "test"


def explained(healths: Sequence[Health], limits: Limits) -> List[str]:
    """One `family<TAB><root><TAB><what><TAB><where><TAB><detail>` line for each finding behind a measured family (the lines
    a ratchet-explain family <root> reads, as ratchets.quality.FamilyReport writes them)."""
    out: List[str] = []
    for h in families.ranked(healths, limits):
        key = h.family.root.id

        def line(what: str, where: str, detail: str) -> None:
            out.append(f"family\t{key}\t{what}\t{where}\t{detail}")
        dominant = h.dominant()
        line("score", h.family.root.where, f"{h.score()}: smell {h.smell()} over {h.judged} judged of {h.members} members "
             f"({h.production} production, {h.scenario} scenario-data stubs), bypass {len(h.bypassing)} of {len(h.wrapping)} wrappers; "
             + ", ".join(f"{component(k)} {c:.0f}" for k, c in h.contributions()))
        line("dominant", h.family.root.where, f"{component(dominant) if dominant else 'none'}: {why(h)}")
        for m, p in contributors(h)[:CONTRIBUTORS]:
            line("contributor", m.where, f"{label(m)} ({kind_of(m)}): {p} points")
        explain_findings(h, line)
    return out


Finding = Tuple[str, str, str]  # what, where, detail


def structure(h: Health) -> List[Finding]:
    """A family's bases (a forwarding one named so) and members."""
    forwarding = {b.id for b in h.forwarding}
    return [("forwarding-base" if b.id in forwarding else "base", b.where, b.id) for b in h.family.bases] + \
        [("member", m.where, f"{label(m)} ({kind_of(m)})") for m in h.family.members]


def copies_of(c: families.SharedClone) -> str:
    return " ".join(f"{t.path}:{start[0]}-{end[0]}" for t, start, end in c.copies)


def helpers_of(k: families.Concept) -> str:
    return " ".join(f"{t.path}:{helper.line}" for t, helper in k.copies)


def drift_detail(d: families.Drift) -> str:
    return f"{d.shape}: " + ", ".join(map(label, d.fakes)) + " (test) copy " + ", ".join(map(label, d.production)) + " (production)"


def smells(h: Health) -> List[Finding]:
    """A family's clones, concepts, bypasses, methods past a limit and drift."""
    forwarding = " / ".join(f.name for f in h.forwarding)
    return [("clone", copies_of(c), f"{c.tokens} tokens over {len(c.members)} members") for c in h.clones] + \
        [("concept", helpers_of(k), f"{k.name} in {len(k.members)} members") for k in h.concepts] + \
        [("bypass", b.where, f"{label(b)} wraps the family's type but does not reach {forwarding}") for b in h.bypassing] + \
        [("over-limit", f"{m.path}:{o.line}", f"{label(m)}.{o.name}: {o.what}") for m, o in h.over_limit] + \
        [("drift", " ".join(f.where for f in d.fakes), drift_detail(d)) for d in h.drifting]


def explain_findings(h: Health, line: Callable[[str, str, str], None]) -> None:
    """The bases, members, clones, concepts, bypasses, methods past a limit and drift behind a family."""
    for what, where, detail in structure(h) + smells(h):
        line(what, where, detail)


# ── the families kept on purpose ──

JS_EXTENSIONS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")


def language_of(key: str) -> str:
    """A family key's language: "js" for a JS/TS source's root (`<path>:<name>`), else "py"."""
    return "js" if key.split(":", 1)[0].endswith(JS_EXTENSIONS) else "py"


def excepted(table_text: str) -> Dict[str, float]:
    """The roots the consumer's family-exceptions table keeps, each with its limit (its score when kept); the rows' dates, whys and
    trailers are the table's own check's."""
    rows = data_cells(table_text)
    return {cells[1]: float(cells[4]) for cells in rows if len(cells) >= 5 and cells[0] == "family" and is_number(cells[4])}


def is_number(text: str) -> bool:
    return text.replace(".", "", 1).isdigit()


def left_to_table(measured: Sequence[Row], table_text: str) -> List[Row]:
    """The rows the ratchet holds: a kept family's rows, its components too, are the table's while its score stays within the
    row's limit; past it, they are held again (a new row: refused)."""
    kept = excepted(table_text)
    scores = {r[1]: r[2] for r in measured if r[0] == "family"}
    within = {key for key, limit in kept.items() if scores.get(key, 0.0) <= limit}
    return [r for r in measured if r[0] == "limit" or r[1] not in within]


def held(healths: Sequence[Health], limits: Limits, kept: str) -> List[Row]:
    """The family rows a language's ratchet holds: each measured family (its limit rows aside), a kept family's left to its table."""
    return left_to_table([r for r in rows(healths, limits) if r[0] != "limit"], kept)


class Said(NamedTuple):
    report: str          # the ranked families, markdown
    explained: str       # the `family` lines a ratchet-explain reads
    lines: List[str]     # each family past the limit: its rows, dominant component and members to fix first


def said(healths: Sequence[Health], limits: Limits, language: str) -> Said:
    """What a language's families say: the report, the explanation and the lines to print."""
    return Said("\n".join(report(healths, limits, {"py": "Python", "js": "JS/TS"}[language])) + "\n",
                "".join(f"{line}\n" for line in explained(healths, limits)), past_lines(healths, limits))


def text_of(rows: Sequence[Row]) -> str:
    """The rows as a `kind<TAB>key<TAB>value` file."""
    return "".join(f"{kind}\t{key}\t{value:g}\n" for kind, key, value in rows)


def summary(healths: Sequence[Health], top: int, language: str) -> List[str]:
    """The line a run prints -- how many families, measured, past the limit -- and the `top` worst measured ones."""
    limits = Limits()
    ranked = families.ranked(healths, limits)
    head = f"{language} families: {len(healths)} families, {len(ranked)} measured, {len(families.past(healths, limits))} past {limits.score}"
    return [head] + [f"{h.family.root.id}  score {h.score()}  members {h.members} (judged {h.judged}, production {h.production}, "
                     f"scenario {h.scenario})  " + " ".join(f"{k[7:]} {n}" for k, n in h.components()) for h in ranked[:top]]


def emit(healths: Sequence[Health], files: Files, rows_path: Optional[str], top: int, language: str) -> None:
    """A run's output: the ratchet's rows written to `rows_path` when one was asked for, then the summary printed."""
    if rows_path:
        files.write_text(rows_path, text_of(rows(healths, Limits())))
    print("\n".join(summary(healths, top, language)))


def guarded(tool: str, measure: Callable[[], int], errors: Tuple[Type[Exception], ...]) -> int:
    """`measure`'s exit status; an error of `errors` is said on stderr, exit 2: could not measure."""
    try:
        return measure()
    except errors as error:
        print(f"{tool}: {error}: could not measure", file=sys.stderr)
        return 2
