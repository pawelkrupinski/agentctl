# agentctl, part `checkpass`: one check round of a queued change: main fetched, the change rebased onto it, the hook's checks run, the change marked checked
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.checkmark import mark_checked
from agentctl.checkstart import round_start
from agentctl.checkhook import run_round_checks
from agentctl.machine import MachineProbe
from agentctl.ports import CloneHold, InboxSink, LeaseSet, RunsReader, TimeSource


def run_check_round(st: Any, repo: str, d: str, e: dict[str, Any], i: int, clock: TimeSource, own: Any = None, *, machine: MachineProbe, missing_row_said: set[str], policy_said: dict[Any, Any], production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink, holding: CloneHold, leases: LeaseSet) -> int:
    """One change's check round: main fetched, the change rebased onto it (or its remote run adopted), refused for its
    blame or an unreplayed fix, the hook's checks run, and the change marked checked. 0: the round is over (checked,
    requeued, landed already), 1: the change is rejected. `holding`: the checker's hold of the clone."""
    started = round_start(st, repo, d, e, i, clock, policy_said, inbox=inbox, holding=holding)
    if isinstance(started, int):
        return started
    checks = run_round_checks(st, repo, d, e, started.tree, started.base, started.head, started.adopted, started.commits,
                         clock, own, machine=machine, missing_row_said=missing_row_said, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases)
    if checks.done is not None:
        return checks.done
    mark_checked(st, d, e, i, started.base, started.head, checks.mode, checks.where, checks.known_red)
    return 0
