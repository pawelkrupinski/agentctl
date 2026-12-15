# agentctl, part `timelinecmd`: `agentctl history`, `agentctl analyze`, and maintain's backfill and weekly summary
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# The store and the clock are passed in (cli). On the laptop the store is ci-runner's (RemoteStore): an item's rows, or
# a type's over the window, come over the API through its indexes (eventreader.read_events, with this host's undrained
# offline log merged in); the backfill itself runs there (Store.backfill).

import argparse
import re
from typing import Any, Callable

from agentctl.timeline import analyze, as_json, find_items, history_lines, render_text, render_tsv, top_sinks
from agentctl.checkrows import change_rows_lines, rows_lines, rows_report
from agentctl.eventtrace import EventQuery, traces
from agentctl.eventreader import check_runs_since, read_events
from agentctl.filelog import undrained_rows
from agentctl.driftredstats import drift_lines, drift_report, drift_tsv
from agentctl.batchrecord import attempt_lines, attempt_rows

ITEM_TYPES = ("change", "red", "watch", "batch", "condition", "hold", "revert", "issue", "branch-red",
              "gov-ticket", "inbox", "entry", "sbt-server", "escalation")  # the last five: file-held state (filelog.py)
ANALYZE_TYPES = (*ITEM_TYPES, "drift")  # drift: Main's drift reds' stat (driftredstats), not an item type
WEEK = 7 * 86400
DRIFT_HEAD = "main's drift reds: "
HISTORY_MAX = 5  # items one `history` prints at most


def parse_since(text: str) -> float:
    """Seconds of `7d`, `36h`, `90m`, `3600`."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhd]?)\s*", str(text))
    if not m:
        raise argparse.ArgumentTypeError(f"not a duration: {text!r} (7d, 36h, 90m)")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def item_trace(store: Any, typ: str, iid: str, now: float, pending: list[dict[str, Any]]) -> Any:
    """Item (typ, iid)'s trace: its rows (eventreader.read_events: the store's, the backfill's, this host's undrained)."""
    return traces(read_events(store, EventQuery(typ, iid), pending), now).get((typ, iid))


def traced(store: Any, hits: list[tuple[str, dict[str, Any]]], now: float) -> list[tuple[dict[str, Any], Any]]:
    """(item, its trace) of each hit that has events."""
    pending = undrained_rows()
    shown = [(it, item_trace(store, typ, it["id"], now, pending)) for typ, it in hits]
    return [(it, tr) for it, tr in shown if tr is not None]


def _history_doc(it: dict[str, Any], tr: Any) -> dict[str, Any]:
    return {"type": tr.item_type, "id": it["id"], "state": it["state"], "events": tr.events,
            "segments": [vars(s) for s in tr.segments]}


def referenced_items(store: Any, ref: str) -> list[tuple[str, dict[str, Any]]]:
    """The items `ref` names (timeline.find_items): an exact id is asked of the store item by item, which find_items
    would keep alone anyway; only a part of a name, a sha or a branch reads every item (7.5 MB on the 2026-11-26 copy)."""
    exact = [(t, it) for t in ITEM_TYPES for it in [store.item(t, ref)] if it]
    return exact or find_items({t: store.items(t) for t in ITEM_TYPES}, ref)


def cmd_history(a: argparse.Namespace, store: Any, now: Callable[[], float]) -> int:
    hits = referenced_items(store, a.ref)
    if not hits:
        print(f"history: nothing matches {a.ref!r} (a change, red or watch id, a sha, a branch or worktree)")
        return 1
    t = now()
    shown = traced(store, hits[:HISTORY_MAX], t)
    if a.json:
        print(as_json([_history_doc(it, tr) for it, tr in shown]))
        return 0
    print("\n".join(line for it, tr in shown
                    for line in history_lines(tr, it, t) + change_rows_lines((it.get("data") or {}).get("check_runs") or ())))
    if len(hits) > HISTORY_MAX:
        print(f"  ... and {len(hits) - HISTORY_MAX} more matching items")
    return 0


def cmd_drift_stats(a: argparse.Namespace, store: Any, since: float, now: float) -> int:
    """`analyze --type drift`: Main's drift reds over the window, per landed change, with the hours each took to fix."""
    rep = drift_report(store.items("red"), since, now)
    print(drift_tsv(rep) if a.tsv else as_json(rep) if a.json else "\n".join(drift_lines(rep)), end="" if a.tsv else "\n")
    return 0


def cmd_analyze(a: argparse.Namespace, store: Any, now: Callable[[], float]) -> int:
    t = now()
    since = t - a.since if a.since else 0.0
    if a.type == "drift":
        return cmd_drift_stats(a, store, since, t)
    events = read_events(store, EventQuery(a.type, since=since), undrained_rows())
    if a.tsv:
        trs = traces(events, t, a.type).values()
        print(render_tsv(s for tr in trs for s in tr.segments if s.end >= since), end="")
        return 0
    rep = analyze(events, t, since, a.type)
    if a.type == "change":  # the CI rows the check time went to (checkrows.py)
        rep["check_rows"] = rows_report(check_runs_since(store, since), since)
    if a.type == "batch":  # every attempt, failed and bisected ones with their members and rounds (batchrecord.py)
        rep["attempts"] = attempt_rows(store.items("batch"), since, t)
    print(as_json(rep) if a.json else "\n".join(analysis_lines(rep)))
    return 0


def analysis_lines(rep: dict[str, Any]) -> list[str]:
    """The text of an analysis: the report, then the CI rows (change) or the batch attempts (batch) it carries."""
    extra = [rows_lines(rep["check_rows"])] if "check_rows" in rep else [attempt_lines(rep["attempts"])] if "attempts" in rep else []
    return [render_text(rep), *(line for lines in extra for line in ["", *lines])]


BACKFILL_EVERY = 3600  # s between two backfill passes of the server's tick


def timeline_step(store: Any, now: float, write: Callable[[str, list[str]], Any],
                  fetch_jobs: Callable[[str], list[dict[str, Any]]] | None = None,
                  pause: Callable[[float], Any] = lambda s: None) -> list[str]:
    """The server's tick, on the live store in-process: the backfill (idempotent) at most hourly -- with the rows of
    the old check runs (fetch_jobs: a run's jobs from GitHub, paced by `pause`) --, and the weekly summary of the top
    time sinks to the owner (write: the inbox). Its lines."""
    out = []
    if now - float(store.meta_get("backfill_at", 0) or 0) >= BACKFILL_EVERY:
        n = store.backfill()
        store.meta_set("backfill_at", now)
        runs = store.backfill_check_runs(fetch_jobs, now, pause) if fetch_jobs else 0
        out.append(f"backfill: {n.get('attributed', 0)} attribution(s), {n.get('opened', 0)} opening event(s) derived"
                   + (f", {runs} old check run(s)' rows fetched" if runs else ""))
    said = weekly_time_sinks(store, now, write)
    drift = weekly_drift_stats(store, now, write)
    return out + [line for line in (said, drift) if line]


def weekly_time_sinks(store: Any, now: float, write: Callable[[str, list[str]], Any]) -> str | None:
    """Once a week (the store's meta `time_sinks_at`): the top 3 time sinks of the last 7 days to the owner's inbox."""
    last = float(store.meta_get("time_sinks_at", 0) or 0)
    if now - last < WEEK:
        return None
    rep = analyze(read_events(store, EventQuery("change", since=now - WEEK)), now, now - WEEK)
    sinks = top_sinks(rep)
    cov = rep["coverage"]
    line = (f"TIME SINKS (7 d): {'; '.join(sinks) or 'none'} -- attribution {cov['own']:.0%} own, "
            f"{cov['with_derived']:.0%} with derived (`agentctl analyze --since 7d`)")
    write(line, sinks)
    store.meta_set("time_sinks_at", now)
    return line


def weekly_drift_stats(store: Any, now: float, write: Callable[[str, list[str]], Any]) -> str | None:
    """Once a week (the store's meta `drift_stats_at`): Main's drift reds of the last 7 days, to the inbox."""
    if now - float(store.meta_get("drift_stats_at", 0) or 0) < WEEK:
        return None
    lines = drift_lines(drift_report(store.items("red"), now - WEEK, now))
    write("DRIFT REDS (7 d): " + lines[0].removeprefix(DRIFT_HEAD), lines)
    store.meta_set("drift_stats_at", now)
    return lines[0]


def add_timeline_commands(sub: Any) -> None:
    h = sub.add_parser("history", help="one item's timeline: each state's duration, cause, actor, its commits")
    h.add_argument("ref", help="a change, red or watch id (or a unique part), a sha, a branch or worktree")
    h.add_argument("--json", action="store_true")
    an = sub.add_parser("analyze", help="the queue's time sinks: time per state, variants, rework, refusals, waiting "
                                        "by cause, throughput, outliers, attribution coverage")
    an.add_argument("--since", type=parse_since, default=parse_since("7d"), help="a window (7d, 36h; 0: all)")
    an.add_argument("--type", default="change", choices=(*ANALYZE_TYPES, "check", "precheck", "queue"),
                    help="`check`: every check's timings, reds, flakes and infra (GitHub's runs and the precheck logs); "
                         "`precheck`: p50/p90 and total time per step of the fast precheck (rebase, rules, gates, compile, ...); "
                         "`queue`: lead time, time per state and waiting cause, the queue now (VictoriaLogs, else the store)")
    an.add_argument("--sync-days", dest="backfill_days", type=int, default=0, metavar="N",
                    help="--type check: read GitHub N days back (default: --since); run again to go on past the budget")
    an.add_argument("--source", choices=("auto", "logs", "local"), default="auto",
                    help="--type check: read VictoriaLogs (auto: when reachable and not empty) or the local check log")
    an.add_argument("--no-sync", action="store_true", help="--type check: show the check log as it is")
    an.add_argument("--verdict", action="store_true", help="--type check: per check, catches per 100 changes, flake rate, "
                    "Main reds and silent escapes a week if removed, hours a week, and what to do with it")
    an.add_argument("--steps", action="store_true", help="--type check: also the pre-push steps as rows of the check table (the hook steps section is always shown)")
    fmt = an.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true")
    fmt.add_argument("--tsv", action="store_true", help="every state segment as a TSV row")
