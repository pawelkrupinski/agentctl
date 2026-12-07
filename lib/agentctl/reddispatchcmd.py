# agentctl, part `reddispatchcmd`: `agentctl red dispatch <run>`: its reds offered at top priority and the dispatcher run now
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.repos import scan_repo_for
from agentctl.fixerdispatchblock import dispatch_blocker
from agentctl.ports import InboxSink, RunsReader
from agentctl.redrecord import red_what
from agentctl.red import red_put_offer
from agentctl.redoffer import red_offer
from agentctl.offerdispatch import red_dispatcher
from agentctl.redtargets import red_targets


def red_cmd_dispatch(a: Any, st: Any, o_r: Any, *, runs: RunsReader, blocker: dict[Any, Any], inbox: InboxSink) -> Any:
    """`red dispatch <run>`: its reds offered at top priority, the dispatcher run now."""
    b = dispatch_blocker()
    if b:
        print(f"NOT DISPATCHED: {b}")
        return 2
    items = red_targets(st, o_r, a.run, runs=runs)
    if not items:
        print(f"NOT DISPATCHED: #{a.run} names no red on main")
        return 1
    for it in items:
        offer_by_hand(st, it)
    repo = scan_repo_for(o_r, os.path.abspath(a.repo) if getattr(a, "repo", None) else None)
    lines = red_dispatcher(st, o_r, repo, st.clock(), blocker, inbox=inbox)
    print("\n".join(lines) if lines else "\n".join(
        not_dispatched_why(it, st.offer_of(f"red:{it['id']}")) for it in items))
    return 0 if lines else 1


def not_dispatched_why(it: Any, offer: Any) -> str:
    """One red's NOT DISPATCHED line: its state, why (the offer's reason, or what its fix waits for) and what unblocks it."""
    d, state = it["data"], it["state"]
    fix = d.get("fix") or {}
    if state == "fix-pending":
        waits = fix.get("verify") or fix.get("entry") or fix.get("sha") or "a fix on its way"
        return (f"NOT DISPATCHED: {red_what(d)} is fix-pending ({waits}); it is offered again when the decided run "
                f"containing that fix still fails, or when no run decides it by its deadline")
    reason = (offer or {}).get("reason") or state
    return f"NOT DISPATCHED: {red_what(d)} is {state} ({reason}); a fixer takes it when it is offered and a slot is free"


def offer_by_hand(st: Any, it: Any) -> Any:
    """One red offered at top priority (the dispatcher takes it now)."""
    if it["state"] == "red":
        it = red_offer(st, it, f"{red_what(it['data'])}: dispatched by hand")
    store_it = st.item("red", it["id"])
    st.update_item("red", it["id"], store_it["version"], {"priority": -1, "author_tried": True})
    if it["state"] == "offered":
        red_put_offer(st, st.item("red", it["id"]))
