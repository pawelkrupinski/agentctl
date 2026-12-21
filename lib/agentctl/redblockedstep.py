# agentctl, part `redblockedstep`: a red blocked on the owner: a live fixer outranks the block, a linked fix answers it, a lapsed block is re-offered
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.leases import block_lease, lease_meta
from agentctl.redrecord import red_what
from agentctl.redask import red_decision
from agentctl.red import red_move
from agentctl.redoffer import red_offer
from agentctl.redblocklift import red_lift_block
from agentctl.redstepitem import RedStepItem
from agentctl.librarypin import red_library
from agentctl.redaskroute import red_library_route


def blocked_step(i: RedStepItem) -> Any:
    """The step of a red blocked on the owner: a live fixer outranks the block, the red cleared, a linked fix answers
    it, else the block stays or has lapsed."""
    store, it, d, fix, row, block = i.store, i.it, i.d, i.fix, i.row, i.block
    if i.live:
        red_move(store, it, "leased", f"{red_what(d)}: a live fixer outranks the block", data={"holder": row["holder"]})
        return [f"leased {red_what(d)} (over its block)"]
    if i.gone:
        return i.cleared()
    if fix:  # A LINKED FIX ANSWERS THE BLOCK (58f3db9e8a3d, 2026-11-12: on the owner only because the fix was not
        # linked): the red waits for the run that proves it; the owner's question and the block go
        lifted = red_lift_block(store, it, block, f"its fix {fix.get('entry') or str(fix.get('sha'))[:10]} is on its way")
        red_move(store, it, "fix-pending", f"{red_what(d)}: fix {i.fix_name()}"
                 + (f" ({lifted})" if lifted else ""), data={"fix": fix, "cause": None, "block": None, "ask": None})
        return [f"fix-pending {red_what(d)}"]
    return i.acts if block else block_lapsed(i)


def block_lapsed(i: RedStepItem) -> Any:
    """Its block lapsed: the probe passed (verify it), or its justification or max hold is gone."""
    store, it, d, t = i.store, i.it, i.d, i.t
    out = str(lease_meta(store.get(d.get("block") or block_lease(i.key))).get("outcome") or "expired")
    if out.startswith("PROBE PASSED"):
        red_move(store, it, "fix-pending", f"{red_what(d)}: its block's check passes ({out[14:120]}): verifying",
                 data={"fix": {"status": "verify", "at": t, "entry": None, "sha": ""}, "block": None})
        return [f"verifying {red_what(d)} (its block cleared)"]
    library = red_library(d, out)
    if library:  # a LIBRARY red's block lapsed (block_invalid): back to its fixer with the library's route
        return red_library_route(store, it, {"cause": None, "block": None}, library, f"its block ended ({out[:120]})")
    red_offer(store, it, f"{red_what(d)}: its block ended ({out[:120]}): offered again",
              data={"cause": None, "block": None},
              escalate=not (out.startswith(("INVALID", "RELEASED")) or red_decision(d)))
    return [f"re-offered {red_what(d)} (block ended: {out[:60]})"]
