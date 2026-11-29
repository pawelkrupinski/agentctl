# agentctl, part `offerwaits`: why an offer waits: the blocker, the capacity, the repo that cannot be dispatched into
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.escalationtable import crash_loop_hold
from agentctl.paths import tilde
from agentctl.fixersession import claude_trust_gap
from agentctl.blame import blame_waiting
from agentctl.reddispatch import red_backoff_why, red_capacity


def offer_waits_why(store: Any, t: float, off: Any, pic: Any, item: Any, blocker: Any) -> Any:
    """Why the offer cannot be taken now -- its fixer crash-looping, offered to its author, its culprit's blame, the
    backoff, dispatch blocked, the cap -- or None when a fixer may start."""
    after = float(item["data"].get("dispatch_after") or 0)
    cap_why = offer_capacity_why(store, t, off, pic)
    crash_loop = crash_loop_hold(store.items("condition", ["open"]), off["item"])
    if crash_loop:  # ITS FIXER CRASH-LOOPS AT LAUNCH (crashloop.py): not launched again while its condition is open
        return crash_loop
    if off["tier"] == "author":
        return f"offered to its author ({tilde(str((pic.get('author') or {}).get('worktree') or '?'))})"
    if off["tier"] == "blame":
        return blame_waiting(pic.get("blame"))
    if after > t:
        return red_backoff_why(item["data"], after)
    return blocker or cap_why


def offer_capacity_why(store: Any, t: float, off: Any, pic: Any) -> str | None:
    """Why the cap holds the offer back, or None when it has room."""
    # NOTHING STOPS A GATE FIX, EVER (the owner, 2026-10-31): a gate red's fixer starts past the cap, and no fixer
    # waits on laptop pressure (that holds only other work: gov_fits); a gate fixer still counts toward the cap
    free, cap_why = (True, None) if pic.get("gate") else red_capacity(store, t - float(off.get("opened_at") or t), t)
    return None if free else cap_why


def offer_undispatchable_why(po: str, prepo: Any, other_repo: bool) -> str | None:
    """Why a red of repo `po` cannot be dispatched here -- another watched repo's red with no clone on this machine, or a
    clone claude refuses to launch in -- or None."""
    if other_repo and not prepo:
        return f"no clone of {po} on this machine (red-repos.json `clone`)"
    gap = claude_trust_gap(prepo)
    # never a launch claude refuses: said on its offer, dispatched once trusted -- the owner was asked when the repo was
    # registered (fixersession.py trust_asks), never once per offer
    return f"NOT DISPATCHABLE: {gap}" if gap else None
