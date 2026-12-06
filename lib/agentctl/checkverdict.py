# agentctl, part `checkverdict`: THE VERDICT TABLE -- per check: catches per 100 changes, flake rate, Main reds a week and silent escapes a week if it were removed, hours a week, and what to do with it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# `agentctl analyze --type check --verdict`: a count over the log's records (checkrecord.py) and their follow-ups
# (checkfollowup.py), a lookup in the coverage map (checkcoverage.py): nothing is reconstructed. A CATCH is a refusal
# followed by fix_code or dropped; a flake is one `cleared`; a bookkeeping fix and an infra failure count in neither.
# IF REMOVED: each catch the coverage map says a `main:` job also runs would have been a Main red; each it says nothing
# runs would have landed silently. Per WEEK of the window. The ESCAPES are the record of what really happened (checkescape.py):
# the reds of Main that this check also runs, `moved` (after the check left the landing path) or `missed` (while on it), with
# the median time to fix; `flake_tree` counts the refusals cleared by a pass on another commit with the same tree. Thin data is said (`n` runs, `changes` checked).

from typing import Any, Iterable
from agentctl.checkcoverage import CHECK_COVERAGE, MOVED_TO_MAIN, UNCHECKED, coverage_key
from agentctl.checkdecisions import decided_recommendation, fail_fast_value_s
from agentctl.checkfollowup import change_slug, current_followups
from agentctl.checkrecord import CheckRec
from agentctl.percentile import pct

KEEP_PER_100 = 3.0   # catches per 100 checked changes from which a check is kept whatever it costs
THIN_RUNS = 30       # runs below which a verdict is said to rest on thin data
WEEK = 7 * 86400.0


def _fail_fast_words(row: dict[str, Any]) -> str:
    """keep / drop for a fail-fast step: its catches' saved landing-check time against its own cost."""
    saved, cost = row["fail_fast_saved_s"], row["cost_s"]
    return f"{'keep' if saved >= cost else 'drop'}: fail-fast, saves {saved / 60:.0f} min of landing check for {cost / 60:.0f} min of its own"


def recommendation(row: dict[str, Any]) -> str:
    """keep / move to main after landing / drop, from the row's own numbers (the rule is the owner's to change: these constants);
    a check the owner decided on (checkdecisions.OWNER_DECISIONS) says his decision instead, flagged when its numbers cross the
    decision's threshold; a fail-fast step is dropped only when its catches save less landing-check time than it costs; a check
    already moved (MOVED_TO_MAIN) says so."""
    if row["decision"]:
        return row["decision"]
    if row["fail_fast_saved_s"] is not None:
        return _fail_fast_words(row)
    if row["check"] in MOVED_TO_MAIN:
        return f"moved to main after landing ({MOVED_TO_MAIN[row['check']]})"
    return _by_numbers(row)


def _by_numbers(row: dict[str, Any]) -> str:
    """keep / move to main after landing / drop from the row's own catches and coverage, with `(thin data)` under THIN_RUNS runs."""
    if row["catches"] and (row["catches_per_100"] >= KEEP_PER_100 or row["silent_per_week"] > 0):
        return "keep"
    thin = " (thin data)" if row["n"] < THIN_RUNS else ""
    if row["covered_by"] and row["covered_by"].startswith("main:"):
        return "move to main after landing" + thin
    return ("drop" if row["covered_by"] else "keep: nothing else runs it, no catch seen") + thin


def _followup_counts(follows: list[CheckRec]) -> dict[str, int]:
    """The follow-ups by class, and `tree`: those cleared by a pass on another commit with the same tree."""
    return {**{c: sum(f["outcome"] == c for f in follows) for c in ("cleared", "fix_code", "fix_bookkeeping", "dropped")},
            "tree": sum(f.get("cleared_by") == "tree" for f in follows)}


def _escape_stats(escapes: list[CheckRec]) -> dict[str, Any]:
    """How many Main reds this check also runs went through, how many after it left the landing path, the median hours to fix."""
    fixes = [float(e["fixed_after_s"]) for e in escapes if e.get("fixed_after_s") is not None]
    return {"escapes": len(escapes), "escapes_moved": sum(e["outcome"] == "moved" for e in escapes), "escape_fix_p50_s": pct(fixes, 0.5)}


def _row(key: str, runs: list[CheckRec], follows: list[CheckRec], escapes: list[CheckRec], changes: int, weeks: float) -> dict[str, Any]:
    follows = current_followups(follows)
    by = _followup_counts(follows)
    flake_tree = by.pop("tree")
    catches = by["fix_code"] + by["dropped"]
    covered = CHECK_COVERAGE.get(key, "none")
    covered = None if covered.startswith("none") else covered
    durs = [float(r["duration_s"]) for r in runs if r.get("duration_s") is not None]
    main_covered = bool(covered and covered.startswith("main:"))
    per_100 = 100.0 * catches / max(changes, 1)
    silent = catches / weeks if covered is None else 0.0
    row = {"check": key, "n": len(runs), "changes": changes, "refusals": len(follows), **by, "catches": catches,
           "catches_per_100": per_100,
           "flake_rate": by["cleared"] / max(len(follows), 1),
           "flake_tree": flake_tree, **_escape_stats(escapes), "covered_by": covered, "in_map": key in CHECK_COVERAGE,
           "main_reds_per_week": catches / weeks if main_covered else 0.0,
           "silent_per_week": silent,
           "cost_s": sum(durs), "fail_fast_saved_s": fail_fast_value_s(key, catches),
           "p50_s": pct(durs, 0.5), "p90_s": pct(durs, 0.9),
           "hours_per_week": sum(durs) / 3600 / weeks if key.split(":")[0] != "hook" else None}
    decision = decided_recommendation(key, per_100, len(escapes), silent, weeks)
    return {**row, "decision": decision, "recommendation": recommendation({**row, "decision": decision})}


def _by_check(recs: list[CheckRec]) -> tuple[dict[str, list[CheckRec]], dict[str, list[CheckRec]], dict[str, list[CheckRec]], dict[str, set[str]]]:
    """(runs, follow-ups, escapes, changes checked) by coverage key / by scope."""
    runs: dict[str, list[CheckRec]] = {}
    follows: dict[str, list[CheckRec]] = {}
    escapes: dict[str, list[CheckRec]] = {}
    changes: dict[str, set[str]] = {"landing": set(), "laptop": set()}
    for r in recs:
        if r.get("source") == "followup":
            follows.setdefault(r["ckey"], []).append(r)
        elif r.get("source") == "escape":
            escapes.setdefault(r["ckey"], []).append(r)
        else:
            runs.setdefault(coverage_key(r["level"], r["source"], r["check"]), []).append(r)
            changes[r["scope"]].add(change_slug(r.get("id")))
    return runs, follows, escapes, changes


def _weeks(recs: list[CheckRec], since: float, now: float) -> dict[str, float]:
    """The window in weeks per scope (landing: GitHub's records, laptop: the precheck's), from `since`, else the scope's
    oldest record -- the sources reach back unequally; under a day counts as a day."""
    out = {}
    for scope in ("landing", "laptop"):
        start = since or min((float(r.get("start") or now) for r in recs if r["scope"] == scope and r.get("source") != "escape"), default=now)
        out[scope] = max(now - start, 86400.0) / WEEK
    return out


def scope_of(key: str) -> str:
    return "laptop" if key.startswith("precheck") else "landing"


def verdict(records: Iterable[CheckRec], since: float, now: float) -> dict[str, Any]:
    """The table over the records ended at or after `since`: {weeks, rows: [..by hours a week then catches]}. The records are
    those of landing checks and the fast precheck (scope landing / laptop)."""
    recs = [r for r in records if (r.get("scope") in ("landing", "laptop") or r.get("source") == "escape") and float(r.get("end") or r.get("start") or 0) >= since]
    weeks = _weeks(recs, since, now)
    runs, follows, escapes, changes = _by_check(recs)
    rows = [_row(k, runs.get(k, []), follows.get(k, []), escapes.get(k, []), len(changes[scope_of(k)]), weeks[scope_of(k)])
            for k in sorted(set(runs) | set(follows) | set(escapes)) if k not in UNCHECKED]
    rows.sort(key=lambda r: (-(r["hours_per_week"] or 0), -r["catches"]))
    return {"since": since, "weeks": weeks["landing"], "precheck_weeks": weeks["laptop"], "rows": rows}


def render_verdict(rep: dict[str, Any]) -> str:
    out = [f"verdict over {rep['weeks']:.1f} week(s) of landing checks, {rep['precheck_weeks']:.1f} of precheck: check  runs  changes  catches/100  flake  tree-flakes  escapes (moved) fix p50  main reds/wk if removed  silent/wk  h/wk  p50  p90  covered by  -> recommendation"]
    for r in rep["rows"]:
        h = "n/a" if r["hours_per_week"] is None else f"{r['hours_per_week']:.1f}"
        out.append(f"  {r['check']}  {r['n']}  {r['changes']}  {r['catches']} = {r['catches_per_100']:.1f}  {r['flake_rate']:.0%}  "
                   f"{r['flake_tree']}  {r['escapes']} ({r['escapes_moved']}) {_s(r['escape_fix_p50_s'])}  {r['main_reds_per_week']:.2f}  {r['silent_per_week']:.2f}  {h}  {_s(r['p50_s'])}  {_s(r['p90_s'])}  "
                   f"{r['covered_by'] or 'none'}{'' if r['in_map'] else ' (NO ROW)'}  -> {r['recommendation']}")
    return "\n".join(out)


def _s(x: Any) -> str:
    return "-" if x is None else f"{x:.0f}s"
