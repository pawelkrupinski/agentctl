# agentctl, part `owner`: a long-lived red family owner started: its worktree and notebook, its record, its wrapper
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from contextlib import suppress
from typing import Any, Mapping, Sequence
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import iso_at
from agentctl.procs import process_cwds, process_start
from agentctl.owners import owner_dir, owner_lease, owner_record_path
from agentctl.ownerleases import owner_hand
from agentctl.ownerworktree import OWNER_NOTEBOOK, ensure_notebook, owner_worktree
from agentctl.ownerheartbeat import owner_start_beat
from agentctl.ownerspawn import spawn_owner_wrapper
from agentctl.ownerspawn import owner_started_line
from agentctl.ports import InboxSink, LeaseRows


def owner_spawn(store: LeaseRows, o_r: str, repo: str, fam: str, off: Mapping[str, Any], took: Mapping[str, Any],
                extra: Sequence[Mapping[str, Any]] = (), *, inbox: InboxSink) -> tuple[bool, str]:
    """Start (or restart, after it died) the family's owner: its worktree and notebook kept, the taken leases handed
    to it, its heartbeat taken for it (ONE START PER FAMILY), its wrapper detached. (ok, message)."""
    rec: dict[str, Any] = read_record(owner_record_path(fam)) or {"family": fam, "restarts": -1}
    wt = owner_worktree(repo, fam, rec, process_cwds().values())
    if not wt:
        return False, f"RED OWNER {fam}: NOT STARTED: no worktree"
    now = store.clock()
    for x in [{"name": off["lease"], **took}] + [dict(x) for x in extra]:
        owner_hand(fam, x["name"], x, now)
    nb = os.path.join(wt, OWNER_NOTEBOOK)
    hb = owner_start_beat(store, fam, wt, nb)
    if "held" in hb:  # another pass started it a moment ago: the red is the starting owner's next turn
        return True, f"RED OWNER {fam}: already starting ({hb['held']['holder']}): red {off['lease']} handed to it"
    ensure_notebook(nb, fam)
    restarted = bool(rec.get("started"))
    # A RESTART CONTINUES (2026-11-03): the turn count, the session (rec["session"], resumed or adopted by the wrapper),
    # the worktree and the notebook go on; the last spell's end is kept for the resumed session's first prompt
    rec.update(family=fam, worktree=wt, notebook=nb, repo=repo, o_r=o_r, started=iso_at(store.clock()), ended=None, verdict=None,
               last_end=rec.get("verdict") or rec.get("last_end"), turn=int(rec.get("turn") or 0), bg_id=None,
               pid=None, in_turn=False, progress_at=None,
               restarts=int(rec.get("restarts", -1)) + 1, log=os.path.join(owner_dir(fam), "owner.log"))
    write_json(owner_record_path(fam), rec)
    with suppress(OSError):  # a STOP left by an earlier spell would stop this one at its first pass
        os.unlink(os.path.join(wt, "RED-STOP.md"))
    try:
        p = spawn_owner_wrapper(rec["log"], o_r, fam, repo, wt, hb)
    except OSError as e:  # never a heartbeat held for a wrapper that never ran
        store.release(owner_lease(fam), hb["epoch"], hb["secret"], outcome=f"NOT STARTED: {e}")
        return False, f"RED OWNER {fam}: NOT STARTED: {e}"
    rec.update(pid=p.pid, process_start=process_start(p.pid))
    write_json(owner_record_path(fam), rec)
    line = owner_started_line(fam, restarted, p.pid, wt, off["picture"])
    inbox.write("red", line, [], [], 0, cwd=wt)
    return True, line


