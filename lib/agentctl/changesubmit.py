# agentctl, part `changesubmit`: a change submission (POST /v1/changes): validated and refused or queued, the stranded items it supersedes
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from typing import Any
from agentctl.ports import ItemStore, QueueEntry
from agentctl.statemachines import StaleVersion, TerminalState, open_items
from agentctl.trailers import do_not_land
from agentctl.repos import server_repo
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.queuesubmit import SUBMIT_FIELDS
from agentctl.blamerefusal import blame_land_refusal
from agentctl.changequeue import queue_change
from agentctl.redfixclash import fix_clash


def check_submission(repo: str, body: dict[str, Any]) -> None:
    """Raise ValueError unless body is a well-formed change submission and repo is cloned."""
    if not os.path.isdir(repo):
        raise ValueError(f"the reconciler has not cloned {repo} yet")
    missing = [k for k in ("worktree", "head", "commits") if not body.get(k)]
    if missing or not re.fullmatch(r"[0-9a-f]{40}", str(body.get("head"))):
        raise ValueError(f"a change needs worktree, head (a full sha) and commits; missing or bad: {missing or ['head']}")
    if body.get("id") and not re.fullmatch(r"[\w.-]{1,120}", body["id"]):
        raise ValueError("a bad change id")


def submit_change(st: ItemStore, body: dict[str, Any], repo: str | None = None) -> dict[str, Any]:
    """POST /v1/changes: a change the laptop pushed to refs/heads/land/<id> becomes a queued entry of the server's queue."""
    checkout = repo or server_repo()
    check_submission(checkout, body)
    commits = body["commits"] if isinstance(body["commits"], list) else str(body["commits"]).split()
    why = do_not_land(checkout, commits, body.get("branch") or "") or blame_land_refusal(checkout, commits, st, body.get("worktree"))
    if why:
        raise ValueError(f"NOT LANDED: {why}")
    fix_clash(st, body)  # a red another change fixes already refuses; one another session holds tells both
    d = waiting_state(checkout)[0]
    e, ahead = queue_change(st, d, {k: body.get(k) for k in SUBMIT_FIELDS}, body.get("id"))
    supersede_stranded(d, e, st)
    return {"id": e["id"], "seq": e["seq"], "ahead": ahead}


def supersede_stranded(d: str, e: QueueEntry, st: ItemStore) -> None:
    """A submission replaces every older open item of the same worktree that no entry carries (queue_change supersedes
    the entries; an item mirrored from another host's queue has none): SUPERSEDED, never left waiting."""
    carried = {x["id"] for x in ChangeRecords(st, d).every()}
    for it in open_items(st, "change"):
        dd = it.get("data") or {}
        if it["id"] in carried or \
                os.path.realpath(dd.get("worktree") or "") != os.path.realpath(e.get("worktree") or ""):
            continue
        try:
            st.transition("change", it["id"], "superseded", it["version"], data={"superseded_by": e["id"]},
                          event={"cause": "superseded", "text": f"SUPERSEDED {it['id']} by {e['id']}: {e['worktree']} submitted again",
                                 "refs": {"entry": it["id"]}})
        except (StaleVersion, TerminalState):
            pass
