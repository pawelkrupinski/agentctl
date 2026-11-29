# agentctl, part `orphanrefusal`: work that says it is not for landing: a branch name, a Hold trailer or a do-not-land mark, never submitted as an orphan
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
import re
from agentctl.core import branch_of
from agentctl.trailers import do_not_land, held_commit


# NOT FOR LANDING (2026-11-06 22:51Z, es-gate-check: a check/* worktree holding a gate re-enable the owner holds was
# queued as an orphan). Nothing submits, unasked, work that says it is not for landing: a branch named check/*,
# measure/*, experiment/*, probe/*, prototype/*, spike/*, wip-* or wip/*, or a commit with a `Hold: <why>` trailer
# (held_commit; `land --release-hold` is the owner's go). Such a worktree is said once (`orphan <name>: not submitted
# (...)`) and never escalated: it is not stranded, it is kept.
ORPHAN_NOT_FOR_LANDING = re.compile(r"^((check|measure|experiment|probe|prototype|spike)/|wip[-/])", re.I)


def orphan_branch_refusal(branch: Optional[str]) -> Optional[str]:
    if ORPHAN_NOT_FOR_LANDING.match(branch or ""):
        return f"branch {branch} is not for landing"
    return None


def orphan_refusal(wt: str, commits: Any) -> Optional[str]:
    """Why orphan duty must never submit this worktree's commits (not for landing), or None."""
    return orphan_branch_refusal(branch_of(wt)) or held_commit(wt, commits) or do_not_land(wt, commits, branch_of(wt))
