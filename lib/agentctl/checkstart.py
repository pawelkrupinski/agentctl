# agentctl, part `checkstart`: a check round's start, before its checks: marked checking, main fetched, the change rebased, its refusals
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, NamedTuple
from agentctl.waiting import waiting_commits
from agentctl.checkmark import mark_checking, mark_tip
from agentctl.checkbase import adopted_run, round_base
from agentctl.checkhead import round_ended, round_head
from agentctl.checkrefusal import tip_refused
from agentctl.ports import CloneHold, InboxSink, TimeSource


class RoundTree(NamedTuple):
    """What a round that goes on to its checks stands on: the check tree, main's sha, the change's head on it, the
    adopted run's record (empty for a new round) and the change's commits."""
    tree: Any
    base: str
    head: str
    adopted: dict[str, Any]
    commits: Any


def round_start(st: Any, repo: str, d: str, e: dict[str, Any], i: int, clock: TimeSource, said: dict[Any, Any], *, inbox: InboxSink, holding: CloneHold) -> int | RoundTree:
    """The round up to its checks: main fetched, the change rebased onto it (or its remote run adopted), refused for its
    blame or an unreplayed fix. The round's exit code when it is over (0: checked already, requeued, landed already;
    1: the change is rejected), else what its checks stand on."""
    mark_checking(st, d, e)
    base = round_base(st, repo, d, e, clock, inbox=inbox, holding=holding)
    if base is None:
        return 0
    rem = e.get("remote") or {}
    adopt = adopted_run(repo, e, rem, base)
    tree, head, via, base, conflicts = round_head(st, d, e, repo, i, base, rem, adopt)
    ended = round_ended(st, d, e, tree, base, head, via, conflicts)
    if ended is not None:
        return ended
    mark_tip(st, d, e, head)
    commits = waiting_commits(tree, base, head)
    if tip_refused(st, repo, d, e, tree, commits, base, said):
        return 1
    return RoundTree(tree, base, head, rem if adopt else {}, commits)
