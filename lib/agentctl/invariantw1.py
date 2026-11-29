# agentctl, part `invariantw1`: W1, the change invariant: no unlanded change older than its state's table allows, with the batch and the gate it waits behind
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.clock import Clock
from agentctl.timefmt import hhmmz, parse_time
from agentctl.core import SHORT
from agentctl.agewords import fmt_age
from agentctl.repos import movies_repo_path
from agentctl.cistate import ci_state_load, snapshot_gate_reds
from agentctl.landedchange import close_landed_changes
from agentctl.changerows import change_rows
from agentctl.redfixstall import W1_HARD_FACTOR, change_progress
from agentctl.w1judge import W1Judge, w1_since


def w1_gate_reds(o_r, now_):
    """(seconds the gate has been red, the red gate rows as "<workflow> #N since HH:MMZ", comma-joined) read from the
    CI snapshot itself; (0.0, "") when every gate workflow is green, (0.0, None) with no snapshot. 2026-11-22: the gate
    was red on Identity takes #349 for 7 h while Main was green, and W1 said "waiting for green while main is green":
    it read the gate from the PUBLISHED summary line, which goes unread past 180 s (a starved processor), and named no
    row."""
    snap = ci_state_load(o_r)
    if not snap:
        return 0.0, None
    reds = [g for g in snapshot_gate_reds(snap) if g.get("since")]
    if not reds:
        return 0.0, ""
    starts = [parse_time(g["since"]).timestamp() for g in reds]
    rows = ", ".join(f"{g.get('workflow') or g.get('name') or '?'} #{(g.get('decided') or {}).get('number')} since "
                     f"{hhmmz(parse_time(g['since']).timestamp())}" for g in reds)
    return now_ - min(starts), rows


def inv_w1(clock: Clock, st: Any, looked: dict[str, float]) -> tuple[bool, str]:
    """W1: no UNLANDED change of the one queue (the store's open items, after the landed-by-content look) older than
    W1_MAX (while main is red: past the red's own start) is outside what its state's table allows (change_progress);
    none at all older than W1_HARD_FACTOR x that. Names the change and why it has not landed. looked: when each change
    was last looked for on main (Caches.landed_looked: the landed look's throttle)."""
    repo = movies_repo_path()
    if os.path.isdir(repo):
        close_landed_changes(repo, clock, store=st, looked=looked)
    open_ = [r for r in change_rows(st) if r["state"] in ("queued", "checking", "checked", "waiting")]
    if not open_:
        return True, "no change waits"
    t = clock.time()
    oldest = min(open_, key=w1_since)
    red_since, holding = w1_gate_reds(SHORT["movies"], t)
    judge = W1Judge(st, t, red_since, holding)
    for r in sorted(open_, key=w1_since):
        bad = judge.offence(r)
        if bad:
            age, off = bad
            return False, f"unlanded change {r['id']} ({r['state']}: {off}) is {fmt_age(age)} old" + \
                (f", the gate red for {fmt_age(red_since)} ({holding})" if red_since else "")
    age = t - w1_since(oldest)
    return True, (f"oldest unlanded change {oldest['id']} ({oldest['state']}) is {fmt_age(age)} old, "
                  "within what its state's table allows")
