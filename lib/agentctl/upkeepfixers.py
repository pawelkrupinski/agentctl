# agentctl, part `upkeepfixers`: the upkeep's closing of the ended fixers' worktrees whose reds are closed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.ports import ItemStore
from agentctl.fixerrecords import fixer_records
from agentctl.redrecord import red_active
from agentctl.worktreeclose import close_worktree
from agentctl.core import dir_exists


def close_finished_fixer_trees(st: ItemStore) -> list[str]:
    """Each ended fixer's worktree whose red is closed: closed when proven merged, clean and unused (close_worktree
    keeps it otherwise and says why). Returns the lines."""
    try:
        open_keys = {it["data"].get("key") for it in red_active(st).values()}
    except Exception:
        return []
    out: list[str] = []
    for rec in fixer_records():
        wt = rec.get("worktree")
        if rec.get("alive") or not rec.get("ended") or rec.get("orphan") or not wt or not dir_exists(wt):
            continue
        if rec.get("key") in open_keys:
            continue
        out.append(close_worktree(wt, st.clock()))
    return out
