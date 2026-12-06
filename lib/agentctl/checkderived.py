# agentctl, part `checkderived`: THE DERIVED RECORDS' SYNC -- the follow-ups of the refusals (trees compared) and the escapes of Main's reds, appended to the check log after each sync
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.checkescape import escape_sync
from agentctl.checkfollowup import followup_sync
from agentctl.checklog import CheckLog
from agentctl.checksync import CHECK_PACE, CHECK_REPO, CheckRunSource
from agentctl.checktrees import TreeCache, TreeLookup

TREE_BUDGET = 60  # commits whose tree is asked of GitHub a pass (cached for good, so a backfill goes on over passes)


def derived_sync(log: CheckLog, source: CheckRunSource, now: float, pause: Callable[[float], Any], trees: TreeCache) -> None:
    """Record the follow-ups known now (checkfollowup.py; a tree is asked of GitHub paced, TREE_BUDGET a pass) and the
    escapes whose fix is known (checkescape.py)."""
    lookup = TreeLookup(lambda sha: (pause(CHECK_PACE), source.commit_tree(CHECK_REPO, sha))[1], trees, TREE_BUDGET)
    followup_sync(log, now, lambda base, head: source.changed_paths(CHECK_REPO, base, head), lookup)
    escape_sync(log)
