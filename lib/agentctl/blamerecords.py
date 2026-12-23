# agentctl, part `blamerecords`: blame's records: the reverts withdrawn or refuted, the land refusal they answer, a withdrawn revert's worktree and changes
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.repos import movies_repo_path
from agentctl.lander import blame_change_key, blame_change_name
from agentctl.redrecord import red_what
from agentctl.red import red_stop_holder
from agentctl.fixerdispatchlog import red_dispatch_log
from agentctl.culpritrevert import blame_culprit
from agentctl.blameworktree import blame_drop_revert_worktree
from agentctl.blamewithdrawn import landed_revert, record_withdrawal, withdrawn_blame
from agentctl.ports import InboxSink, Item, ItemStore


def blame_withdraw(store: ItemStore, it: Item, why: str, repo: str | None = None, *, inbox: InboxSink) -> tuple[bool, str]:
    """WITHDRAW a red's blame: its culprit was wrongly decided and its revert has not landed. The blame becomes
    undetermined (the normal fixer flow) with the dead revert recorded under `withdrawn` (blame_records reads it: that
    revert never lands again), the revived lander's lease is stopped, and the worktree blame made for the revert is
    removed. A revert that already landed is not withdrawn: that is a refutation (FIX FAILED relands it). (ok, line)."""
    d = it["data"]
    b = d.get("blame") or {}
    g = blame_culprit(b)
    if not g or b.get("state") not in ("confirmed",):
        return False, f"NOT WITHDRAWN: {red_what(d)} has no confirmed culprit (blame {b.get('state') or 'none'})"
    rv = b.get("revert") or {}
    ch = blame_change_key(g)
    repo = repo or movies_repo_path()
    landed = landed_revert(repo, rv, ch)
    if landed:
        return False, landed
    now = store.clock()
    nb = withdrawn_blame(b, ch, rv, why, now)
    red_stop_holder(store, d["key"], f"the blame of {ch} was withdrawn: {why}", "blame withdrawn", force=True)
    dropped = blame_drop_revert_worktree(repo, rv.get("worktree"), ch, why, store, now) if rv.get("worktree") else "no revert worktree"
    line = (f"RED BLAME WITHDRAWN: {red_what(d)}: {blame_change_name(g)} is not the culprit ({why}); its revert never "
            f"lands; {dropped}; the normal fixer flow")
    inbox.write("red", line, [line], [], 0)
    red_dispatch_log(d, line, now)
    record_withdrawal(store, it, nb, line)
    return True, line
