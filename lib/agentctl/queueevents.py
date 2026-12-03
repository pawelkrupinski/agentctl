# agentctl, part `queueevents`: THE QUEUE'S WAITING AS EVENTS -- every closed state segment of a change, and each change's lead time (first queued -> exit) with its re-checks and refusals, as VictoriaLogs lines; and the report over them
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# The owner (2026-12-03): "same for queueing / waiting stats - times / timings etc". The trace is the store's own
# (eventtrace.py: segments of one item in one state, with their cause); an event is one CLOSED segment (an open stay is not
# a duration yet) keyed `seg:<change>:<state>:<start>`, and one lead-time line per change that ended, keyed `lead:<change>`,
# so shipping them again posts nothing (checkevents.ship). The report is computed from the EVENT lines whether they come
# from the online store or are built here from the local store: one derivation, so the CLI and the dashboard agree.

import collections
from typing import Any, Callable, Iterable
from agentctl.eventtrace import ItemTrace, ends_item
from agentctl.timefmt import iso_at, iso_epoch
from agentctl.timeline import dist, hum

EVENT_SEGMENT, EVENT_LEAD, EVENT_DEPTH = "agentctl.queue_segment", "agentctl.change_lead", "agentctl.queue_depth"
QUEUE_RECORDS = (EVENT_SEGMENT, EVENT_LEAD, EVENT_DEPTH)
WAITING_STATES = ("queued", "checked", "waiting")


def segment_events(tr: ItemTrace, batch: Any) -> list[dict[str, Any]]:
    """One line per closed segment of the change's trace (the last segment of an item still in a live state is open)."""
    open_last = bool(tr.path) and not ends_item(tr.item_type, tr.path[-1])
    segs = tr.segments[:-1] if open_last else tr.segments
    return [{"record": EVENT_SEGMENT, "source": "agentctl", "key": f"seg:{s.item_id}:{s.state}:{int(s.start)}",
             "_time": iso_at(s.end), "change": s.item_id, "state": s.state, "cause": s.cause or "unattributed",
             "actor": s.actor, "origin": s.origin, "start": s.start, "end": s.end, "duration_s": round(s.length, 1),
             "batch": batch, "_msg": f"{EVENT_SEGMENT} {s.item_id} {s.state} {s.cause or 'unattributed'} {hum(s.length)}"}
            for s in segs if s.length > 0]


def lead_event(tr: ItemTrace, batch: Any) -> dict[str, Any] | None:
    """The lead time of a change that ended: first event -> the ending one, its re-checks (checking stays past the first)
    and refusals (moves into rejected); None while it is live."""
    if not (tr.path and tr.events and ends_item(tr.item_type, tr.path[-1])):
        return None
    first, last = float(tr.events[0]["at"]), float(tr.events[-1]["at"])
    checks = sum(s.state == "checking" for s in tr.segments)
    refusals = sum(e.get("to_state") == "rejected" and e.get("from_state") != "rejected" for e in tr.events)
    return {"record": EVENT_LEAD, "source": "agentctl", "key": f"lead:{tr.item_id}", "_time": iso_at(last), "change": tr.item_id,
            "outcome": tr.path[-1], "lead_s": round(last - first, 1), "rechecks": max(0, checks - 1), "refusals": refusals,
            "batch": batch, "_msg": f"{EVENT_LEAD} {tr.item_id} {tr.path[-1]} {hum(last - first)}"}


def queue_events(trs: Iterable[ItemTrace], batches: dict[str, Any]) -> list[dict[str, Any]]:
    """Every segment and lead line of the traces, `batches` the change id's batch id."""
    out: list[dict[str, Any]] = []
    for tr in trs:
        out += segment_events(tr, batches.get(tr.item_id))
        lead = lead_event(tr, batches.get(tr.item_id))
        out += [lead] if lead else []
    return out


def depth_event(changes: Iterable[dict[str, Any]], now: float) -> dict[str, Any]:
    """The queue right now: how many changes are live, and the oldest one's age (a gauge line, keyed by its minute)."""
    live = [c for c in changes if not ends_item("change", c["state"])]
    oldest = max((now - float(c.get("entered_at") or now) for c in live), default=0.0)
    return {"record": EVENT_DEPTH, "source": "agentctl", "key": f"depth:{int(now // 60)}", "_time": iso_at(now), "depth": len(live),
            "oldest_s": round(oldest, 1), "_msg": f"{EVENT_DEPTH} {len(live)} live, oldest {hum(oldest)}"}


def _f(x: Any) -> float:
    return float(x) if x not in (None, "") else 0.0


def _durations(segs: list[dict[str, Any]], key: Callable[[dict[str, Any]], str | None]) -> dict[str, dict[str, float]]:
    """dist of the segments' durations by `key` (None: left out), the largest total first."""
    groups: dict[str, list[float]] = collections.defaultdict(list)
    for s in segs:
        k = key(s)
        if k is not None:
            groups[k].append(_f(s["duration_s"]))
    return dict(sorted(((k, dist(v)) for k, v in groups.items()), key=lambda kv: -kv[1]["total"]))


def _depth(lines: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest depth gauge, None when there is none."""
    depths = sorted((x for x in lines if x.get("record") == EVENT_DEPTH), key=lambda x: x["_time"])
    return {"depth": int(_f(depths[-1]["depth"])), "oldest_s": _f(depths[-1]["oldest_s"]), "at": depths[-1]["_time"]} if depths else None


def _lead(leads: list[dict[str, Any]]) -> dict[str, Any]:
    return {**dist([_f(x["lead_s"]) for x in leads]), "rechecks": sum(int(_f(x["rechecks"])) for x in leads),
            "refusals": sum(int(_f(x["refusals"])) for x in leads)}


def queue_report(lines: Iterable[dict[str, Any]], since: float, now: float) -> dict[str, Any]:
    """From the event lines (text or numbers): lead time and its re-checks/refusals, hours per state and per waiting cause,
    the newest depth gauge."""
    lines = list(lines)
    segs = [x for x in lines if x.get("record") == EVENT_SEGMENT and _f(x.get("end")) >= since]
    leads = [x for x in lines if x.get("record") == EVENT_LEAD and (iso_epoch(x.get("_time")) or 0.0) >= since]
    return {"since": since, "now": now, "changes": len(leads), "lead": _lead(leads),
            "states": _durations(segs, lambda s: s["state"]),
            "waiting_by_cause": _durations(segs, lambda s: f"{s['state']}: {s['cause']}" if s["state"] in WAITING_STATES else None),
            "depth": _depth(lines)}


def queue_lines(rep: dict[str, Any]) -> list[str]:
    """The report as text."""
    lead = rep["lead"]
    out = [f"lead time (first queued -> exit) of {rep['changes']} change(s): p50 {hum(lead['p50'])}, p90 {hum(lead['p90'])}, "
           f"max {hum(lead['max'])}; {lead['rechecks']} re-check(s), {lead['refusals']} refusal(s)"]
    if rep["depth"]:
        out.append(f"queue now ({rep['depth']['at']}): {rep['depth']['depth']} live change(s), oldest {hum(rep['depth']['oldest_s'])}")
    out.append("time per state: state  n  p50  p90  max  total-h")
    out += [f"  {k}  {d['n']}  {hum(d['p50'])}  {hum(d['p90'])}  {hum(d['max'])}  {d['total'] / 3600:.1f}" for k, d in rep["states"].items()]
    out.append("waiting by cause: state: cause  n  p50  p90  total-h")
    out += [f"  {k}  {d['n']}  {hum(d['p50'])}  {hum(d['p90'])}  {d['total'] / 3600:.1f}" for k, d in rep["waiting_by_cause"].items()]
    return out
