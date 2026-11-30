# agentctl, part `redclaimone`: one red's claim: its lease acquired or renewed, with the meta that says who and where
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.clock import epoch_now
from agentctl.paths import claude_session_id, tilde
from agentctl.redrecord import lease_is_live, red_lease, red_what
from agentctl.red import RED_CLAIM_MAX, RED_CLAIM_TTL
from agentctl.redclaimprogress import red_wt_mark
from agentctl.timefmt import local_hhmm


def claim_meta(it: dict[str, Any], wt: str, who: str, note: str, own: str | None) -> dict[str, Any]:
    return {"kind": "claim", "worktree": wt, "who": who, "note": note, "session": claude_session_id(),
            "gate": bool(it["data"].get("gate")),
            # made inside a dispatched fixer: its family's holder (red_family_holder); an
            # interactive session's claim takes only its red (the owner, 2026-11-08)
            **({"fixer": own} if own else {})}


def claim_one(store: Any, it: dict[str, Any], holder: str, wt: str, who: str, note: str, own: str | None) -> tuple[int, str]:
    """(rc, line) of claiming (or renewing) one red's lease."""
    name = red_lease(it["data"]["key"])
    row = store.get(name)
    if lease_is_live(row, store.clock()) and row["holder"] == holder:
        store.renew(name, row["epoch"], row["secret"], f"beat {epoch_now()}", RED_CLAIM_TTL, note=note or None)
        return 0, f"renewed {red_what(it['data'])} ({name})"
    r = store.acquire(name, holder, RED_CLAIM_TTL, RED_CLAIM_MAX, progress=red_wt_mark(wt), item=f"red:{it['id']}",
                      meta=claim_meta(it, wt, who, note, own))
    if "held" in r:
        return 1, (f"NOT CLAIMED: {red_what(it['data'])} is held by {r['held']['holder']} until "
                   f"{local_hhmm(r['held']['expires_at'])}")
    store.close_offer(f"red:{it['id']}", "taken")
    return 0, (f"claimed {red_what(it['data'])} for {who} ({tilde(wt)}) as {name}"
               + (f": {note}" if note else "") + f"; it lapses after {RED_CLAIM_TTL // 60} min without activity in "
               f"your worktree; release: ~/bin/agentctl red release {it['data']['key']}")
