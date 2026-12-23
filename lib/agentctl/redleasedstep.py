# agentctl, part `redleasedstep`: a leased red's step: its fix, its lease that ended, the diagnosis it is asked for
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.red import red_fix_proven, red_keep_holder, red_move, red_stop_holder
from agentctl.redrecord import red_what
from agentctl.redlease import red_lease_ended
from agentctl.reddiagnosis import red_diagnosis_step
from agentctl.redstepitem import RedStepItem


def leased_step(i: RedStepItem) -> Any:
    """The step of a leased red: its fix on its way (kept by its fixer while no replay proved it), cleared, its lease
    ended, else the holder's diagnosis asked for."""
    store, it, d, fix, row = i.store, i.it, i.d, i.fix, i.row
    if fix and i.live and not red_fix_proven(store, d, fix):  # A FIX WITH NO REPLAY KEEPS ITS FIXER
        red_keep_holder(row, f"your fix {fix.get('entry') or str(fix.get('sha'))[:10]} carries no Fix-Replay "
                             f"agentctl ran (base=FAIL head=PASS): the red stays yours, fix-unproven, until its "
                             f"verification run decides it -- FIX OK or FIX FAILED reaches your inbox", i.t)
        red_move(store, it, "fix-pending", f"{red_what(d)}: fix {i.fix_name()} {fix['status']}"
                 f", unproven: {row['holder']} keeps it", data={"fix": {**fix, "unproven": True}})
        return [f"fix-unproven {red_what(d)} ({row['holder']} keeps it)"]
    if fix:
        red_stop_holder(store, i.key, f"its fix {i.fix_name()} is on its way", "fix submitted")
        return i.fix_pending()
    if i.gone:
        return i.cleared()
    if not i.live:
        return red_lease_ended(store, it, row, i.block, i.t, i.repo, link_reads=i.link_reads, runs=i.runs, inbox=i.inbox,
                               sleeps=i.sleeps, looks=i.looks)
    if row["holder"] != d.get("holder"):
        store.update_item("red", it["id"], it["version"], {"holder": row["holder"]})
    return i.acts + red_diagnosis_step(store, store.item("red", it["id"]), row, i.snap, i.repo, i.o_r, i.t)
