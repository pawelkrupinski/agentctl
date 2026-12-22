# agentctl, part `redfixstall`: a red fix that does not move: why each open change that fixes a red is stalled (the tables W1 and WR read)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import open_items
from agentctl.watchknobs import knob_wr_max
from agentctl.policy import HOLDS
from agentctl.agewords import fmt_age
from agentctl.queuehold import change_hold_stuck
from agentctl.queueslots import checker_alive
from agentctl.changekind import HOLD_SHOWN, change_hold_visible, classify_change, kind_text
from agentctl.ports import InboxSink, Item, LeaseRows, RunsReader, TimeSource


# W1 AND WR READ THE TABLES (2026-11-20, the owner: "fix agentctl issues structurally"; W1 fired 18 times in three weeks,
# 13 of them on a change whose checks were simply running past 2 h -- a live checker lease, renewed on progress, its own
# bound 3 h -- each worked out by hand). A change is judged by its STATE's own table: `checking` with a live checker
# lease progresses; `queued` / `checked` waits on a recorded hold within that hold kind's bound (policy.py HOLDS), which
# the change tick re-derives itself when it goes stale (stuck_recovery); `waiting` waits for a red gate. Only a change
# that is past its bound with none of that -- what the reconciler's own recoveries did not fix -- violates, and so does
# any change past W1_HARD_FACTOR x the bound whatever it waits on (a real wait that long is the owner's to know).
W1_HARD_FACTOR = 3


def change_progress(st: LeaseRows, it: Item, t: float) -> str | None:
    """None when open change item `it` progresses as its state's table says (a live checker; a hold within its bound;
    waiting on a red gate is the caller's), else why not."""
    state = it["state"]
    if state in ("checking", "pushing"):
        return None if checker_alive(st, it["id"]) or state == "pushing" else "its checks run with no live checker"
    if state in HOLD_SHOWN:
        hold = change_hold_visible(st, it, {}, t)
        stuck = change_hold_stuck(st, hold, it, t)
        return stuck
    return None


def red_fix_stalls(st: Any, t: float, facts: dict[str, Any], *, clock: TimeSource, runs: RunsReader, production: dict[str, bool],
                   identity_known: dict[Any, Any], inbox: InboxSink) -> list[str]:
    """Why each open red fix does not move, as WR words it: [text], the changes WR violates on (inv_wr, the liveness line)."""
    lim = knob_wr_max()
    out = []
    for it in open_items(st, "change"):
        k = classify_change(it.get("data") or {}, facts, t, clock=clock, runs=runs, production=production,
                            identity_known=identity_known, inbox=inbox)
        why = k and k["red_fix"] and red_fix_stall(st, it, k, t, lim)
        if why:
            out.append(f"{it['id']} ({kind_text(k)}) {why}")
    return out


def red_fix_stall(st: Any, it: Any, k: dict[str, Any], t: float, lim: float) -> str | None:
    """Open change item `it`, a red fix of kind k: why it does not move, else None."""
    data = it.get("data") or {}
    rule = f": {data['wait_rule']}" if it["state"] == "waiting" and data.get("wait_rule") else ""
    if it["state"] == "waiting" and k["gate_fix"]:
        return f"is waiting for main to turn green{rule}"
    return held_stall(it, data) or slow_stall(st, it, data, t, lim, rule)


def held_stall(it: Any, data: dict[str, Any]) -> str | None:
    """THE HOLD TABLE: a red fix waits on its own resources only, never other work."""
    hold = (data.get("hold") or {}) if it["state"] in HOLD_SHOWN else {}
    hk = HOLDS.get(hold.get("kind") or "")
    return f"is held behind other work: {hold.get('why')}" if hk and not hk.red_fix_ok else None


def slow_stall(st: Any, it: Any, data: dict[str, Any], t: float, lim: float, rule: str) -> str | None:
    """Past WR_MAX since it was queued with its own check not running (or its own tree not busy), within bounds no wait
    behind anything; past W1_HARD_FACTOR x that, whatever it waits on."""
    age = t - float(data.get("submitted_at") or it.get("entered_at") or t)
    progress = change_progress(st, it, t) if age > lim else None
    if age > lim and (progress is not None or age > W1_HARD_FACTOR * lim):
        return f"is {it['state']} {fmt_age(age)} after it was queued" + (f" ({progress})" if progress else "") + rule
    return None


