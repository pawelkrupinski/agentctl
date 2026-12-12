# agentctl, part `checkview`: THE CHECK STATISTICS -- per check: count, median and p90 duration, red rate by kind, flake and infra rate, hours spent and hours queued; a weekly line per check; as text, TSV and JSON
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# What the records (checkrecord.py) do not say is DERIVED here, from the whole window, because a re-run arrives after the
# record it answers: a record is RETRIED when a later attempt of its run, or a later run of the same check on the same
# commit, exists; it is a FLAKE when it was red (test or ratchet) and such a later one PASSED with no code change (same
# sha). A real refusal is a red that is no flake.

import collections
import json
import datetime as dt
from typing import Any, Callable, Iterable
from agentctl.checkrecord import CHECK_REDS, DERIVED_SOURCES, CheckRec
from agentctl.percentile import pct
from agentctl.timeline import hum



def check_row_name(r: CheckRec) -> str:
    """`<workflow>/<check>`; a hook step reads `<workflow>/pre-push <step>`."""
    step = f"pre-push {r['check']}" if r.get("level") == "step" else r["check"]
    return f"{str(r['workflow']).removesuffix('.yml')}/{step}"


def _when(r: CheckRec) -> float:
    return float(r.get("start") or r.get("end") or 0)


def _answered(rows: list[CheckRec]) -> tuple[set[str], set[str]]:
    """(retried, flakes) among the records of one check on one commit: a record not passed that a later one follows is
    retried; a red one a later PASS follows is a flake."""
    rows = sorted(rows, key=_when)
    retried, flakes = set(), set()
    for i, r in enumerate(rows):
        later = rows[i + 1:]
        if r["outcome"] != "pass" and later:
            retried.add(r["key"])
        if r["outcome"] in CHECK_REDS and any(x["outcome"] == "pass" for x in later):
            flakes.add(r["key"])
    return retried, flakes


def retried_and_flakes(records: Iterable[CheckRec]) -> tuple[set[str], set[str]]:
    """(keys of the records a later attempt or run of the same check on the same sha superseded, keys of those that
    were red and are answered by a later pass on that sha). A precheck has no sha: its re-run is the same entry id."""
    groups: dict[tuple[Any, ...], list[CheckRec]] = collections.defaultdict(list)
    for r in (x for x in records if x.get("source") not in DERIVED_SOURCES):
        groups[(check_row_name(r), r.get("sha") or r.get("id"))].append(r)
    answers = [_answered(rows) for rows in groups.values()]
    return set().union(*(a for a, _ in answers)), set().union(*(b for _, b in answers))


def _dist(xs: list[float]) -> dict[str, Any]:
    return {"n": len(xs), "p50": pct(xs, 0.5), "p90": pct(xs, 0.9), "total": sum(xs)}


def _row(rows: list[CheckRec], flakes: set[str], retried: set[str]) -> dict[str, Any]:
    n = len(rows)
    by = collections.Counter(r["outcome"] for r in rows)
    flake = sum(r["key"] in flakes for r in rows)
    took = _dist([float(r["duration_s"]) for r in rows if r.get("duration_s") is not None])
    waited = _dist([float(r["queue_s"]) for r in rows if r.get("queue_s") is not None])
    return {"n": n, "pass": by["pass"], "red_test": by["red_test"], "red_ratchet": by["red_ratchet"],
            "infra": by["infra"], "cancelled": by["cancelled"], "flake": flake,
            "retried": sum(r["key"] in retried for r in rows),
            "real_red": by["red_test"] + by["red_ratchet"] - flake,
            "red_rate": (by["red_test"] + by["red_ratchet"]) / n, "real_red_rate": (by["red_test"] + by["red_ratchet"] - flake) / n,
            "flake_rate": flake / n, "infra_rate": by["infra"] / n, "p50_s": took["p50"], "p90_s": took["p90"],
            "hours": took["total"] / 3600, "queue_p50_s": waited["p50"], "queue_hours": waited["total"] / 3600}


def _week(r: CheckRec) -> str:
    year, week, _ = dt.datetime.fromtimestamp(_when(r), dt.timezone.utc).isocalendar()
    return f"{year}-W{week:02d}"


def _weekly(rows: list[CheckRec], week: str, name: str) -> dict[str, Any]:
    return {"week": week, "check": name, "n": len(rows), "red": sum(x["outcome"] in CHECK_REDS for x in rows),
            "infra": sum(x["outcome"] == "infra" for x in rows),
            "hours": sum(float(x.get("duration_s") or 0) for x in rows) / 3600}


def _grouped(kept: list[CheckRec], key: Callable[[CheckRec], Any]) -> dict[Any, list[CheckRec]]:
    out: dict[Any, list[CheckRec]] = collections.defaultdict(list)
    for r in kept:
        out[key(r)].append(r)
    return out


def check_report(records: list[CheckRec], since: float = 0.0, steps: bool = False) -> dict[str, Any]:
    """Per check name over the records ended at or after `since` (hook steps only with `steps`, they overlap their job's
    time): {window, records, checks: {name: row}, weekly: [{week, check, n, red, infra, hours}]}, checks by hours spent."""
    retried, flakes = retried_and_flakes(records)
    kept = [r for r in records if float(r.get("end") or r.get("start") or 0) >= since and (steps or r.get("level") != "step")
            and r.get("source") not in DERIVED_SOURCES]
    checks = {k: _row(v, flakes, retried) for k, v in _grouped(kept, check_row_name).items()}
    weekly = [_weekly(v, w, c) for (w, c), v in sorted(_grouped(kept, lambda r: (_week(r), check_row_name(r))).items())]
    return {"since": since, "records": len(kept), "checks": dict(sorted(checks.items(), key=lambda kv: -kv[1]["hours"])),
            "weekly": weekly}


def top_time_sinks(rep: dict[str, Any], k: int = 3) -> list[tuple[str, float, float]]:
    """(check, hours run, hours queued) of the k checks that cost the most (run plus queue) time."""
    ranked = sorted(rep["checks"].items(), key=lambda kv: -(kv[1]["hours"] + kv[1]["queue_hours"]))
    return [(n, r["hours"], r["queue_hours"]) for n, r in ranked[:k]]


def top_refusers(rep: dict[str, Any], k: int = 3, min_n: int = 5) -> list[tuple[str, int, float]]:
    """(check, real reds, real red rate) of the k checks refusing most often for real (a flake is no real refusal), by
    count among checks run at least min_n times."""
    ranked = sorted(((n, r) for n, r in rep["checks"].items() if r["n"] >= min_n and r["real_red"] > 0),
                    key=lambda kv: (-kv[1]["real_red"], -kv[1]["real_red_rate"]))
    return [(n, r["real_red"], r["real_red_rate"]) for n, r in ranked[:k]]


def step_report(records: list[CheckRec], since: float, source: str) -> dict[str, dict[str, Any]]:
    """Per step of one `source` (`precheck`: the fast precheck's steps, `hook`: the pre-push hook's), over the records ended
    at or after `since`: {step: {n, p50, p90, total_s, red}}, by total seconds, the largest first. A hook step overlaps its
    job's time and its siblings' (the hook runs some in parallel)."""
    rows = _grouped([r for r in records if r.get("source") == source and r.get("duration_s") is not None
                     and float(r.get("end") or r.get("start") or 0) >= since], lambda r: r["check"])
    out = {}
    for name, rs in rows.items():
        d = _dist([float(r["duration_s"]) for r in rs])
        out[name] = {"n": d["n"], "p50": d["p50"], "p90": d["p90"], "total_s": d["total"],
                     "red": sum(r["outcome"] in CHECK_REDS for r in rs)}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["total_s"]))


def render_steps_text(title: str, steps: dict[str, dict[str, Any]]) -> str:
    """`<title> (step  n  p50  p90  total  red)`, one line per step."""
    out = [f"{title} (step  n  p50  p90  total  red):"]
    out += [f"  {name}  {r['n']}  {hum(r['p50'])}  {hum(r['p90'])}  {hum(r['total_s'])}  {r['red']}" for name, r in steps.items()]
    return "\n".join(out)


def _pc(x: float) -> str:
    return f"{x:.0%}"


def render_check_text(rep: dict[str, Any], k: int = 25) -> str:
    out = [f"checks ({rep['records']} records): check  n  p50  p90  hours  queue-h  red(test/ratchet)  flake  infra  cancelled"]
    for name, r in list(rep["checks"].items())[:k]:
        out.append(f"  {name}  {r['n']}  {hum(r['p50_s'] if r['p50_s'] is not None else float('nan'))}  "
                   f"{hum(r['p90_s'] if r['p90_s'] is not None else float('nan'))}  {r['hours']:.1f}  {r['queue_hours']:.1f}  "
                   f"{_pc(r['red_rate'])} ({r['red_test']}/{r['red_ratchet']}, real {r['real_red']})  "
                   f"{_pc(r['flake_rate'])}  {_pc(r['infra_rate'])}  {r['cancelled']}")
    sinks, refusers = top_time_sinks(rep), top_refusers(rep)
    out.append("time sinks (run + queue hours): " + "; ".join(f"{n} {h:.1f}h + {q:.1f}h queued" for n, h, q in sinks))
    out.append("real refusers: " + "; ".join(f"{n} {c} ({_pc(rate)})" for n, c, rate in refusers))
    out.append("weekly: week  check  n  red  infra  hours")
    out += [f"  {w['week']}  {w['check']}  {w['n']}  {w['red']}  {w['infra']}  {w['hours']:.1f}" for w in rep["weekly"][-k:]]
    return "\n".join(out)


CHECK_TSV_COLUMNS = ("check", "n", "pass", "red_test", "red_ratchet", "infra", "cancelled", "flake", "retried", "real_red",
               "p50_s", "p90_s", "hours", "queue_p50_s", "queue_hours")


def render_check_tsv(rep: dict[str, Any]) -> str:
    rows = ["\t".join(CHECK_TSV_COLUMNS)]
    for name, r in rep["checks"].items():
        rows.append("\t".join([name, *(("" if r[c] is None else f"{r[c]:.1f}" if isinstance(r[c], float) else str(r[c]))
                                       for c in CHECK_TSV_COLUMNS[1:])]))
    return "\n".join(rows) + "\n"


def render_check_json(rep: dict[str, Any]) -> str:
    return json.dumps(rep, indent=1, sort_keys=True)
