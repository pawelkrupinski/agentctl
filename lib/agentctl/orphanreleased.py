# agentctl, part `orphanreleased`: an orphan the probe may close: its commits landed, it was superseded, parked, covered or somebody works in it again
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Optional
from agentctl.repos import movies_repo_path
from agentctl.sessionpaths import session_worktrees
from agentctl.superseded import superseded_mark
from agentctl.changeitems import worktree_change_items
from agentctl.park import parked_mark
from agentctl.orphanrefusal import orphan_refusal
from agentctl.orphanbusy import live_lease_worktrees
from agentctl.orphankey import orphan_key
from agentctl.orphancovered import orphan_covered_by
from agentctl.blamerefusal import blame_land_refusal


def probe_orphan_landed(a: dict[str, Any], store: Any) -> tuple[bool, str]:
    """The orphan's change is on main (by patch), its worktree is gone, or somebody works in it again."""
    wt = a["worktree"]
    if not os.path.isdir(wt):
        return True, f"{wt} is gone"
    repo = a.get("repo") or movies_repo_path()
    commits, key = orphan_key(repo, wt)
    if key != a.get("key"):
        return True, "its commits are on main" if key is None else "its change moved on (new commits)"
    why = orphan_released(wt, commits, store)
    if why:
        return True, why
    return False, f"{len(commits)} commit(s) still not on main, nobody in it"


def orphan_released(wt: str, commits: Any, store: Any) -> Optional[str]:
    """Why the orphan needs nobody any more, though its commits are not on main, or None."""
    rp = os.path.realpath(wt)
    sup = superseded_mark(rp)
    if sup:
        return f"superseded by {sup['by']}"
    dead = blame_land_refusal(wt, commits, store, wt)
    if dead:
        return f"never landed: {dead}"
    kept = orphan_refusal(wt, commits)
    if kept:
        return f"not for landing: {kept}"
    if rp in live_lease_worktrees(store):
        return "a live claim works in it"
    park = parked_mark(rp)
    if park:
        return f"parked: {park['reason']}"
    owner = session_worktrees([rp]).get(rp)
    if owner:
        return f"a live session works in it ({owner})"
    cover = orphan_covered_by(wt, worktree_change_items(wt, store))  # orphan_duty's rule (a): an open change carries it
    return f"covered by {cover}" if cover else None


