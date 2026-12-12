# agentctl, part `changeexecutor`: `waiting check|speculate <id>`: one change's executor, its checks or its speculative verification
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.checkround import check_entry
from agentctl.checkpass import run_check_round
from agentctl.speculationround import speculate_entry
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, RunsReader, TimeSource


def change_executor(verb: str, repo: str, eid: str, clock: TimeSource, store: Any, *, machine: MachineProbe,
                    missing_row_said: set[str], policy_said: dict[Any, Any], production: dict[str, bool], runs: RunsReader,
                    tick_facts: dict[str, Any], inbox: InboxSink) -> int:
    """`waiting check|speculate <id>`: one change's executor -- its checks (checkround.check_entry over
    checkpass.run_check_round) or its speculative verification (speculate_entry)."""
    if verb == "speculate":
        return speculate_entry(repo, eid, clock, store, machine=machine, inbox=inbox)
    check_round = partial(run_check_round, machine=machine, missing_row_said=missing_row_said, policy_said=policy_said,
                          production=production, runs=runs, tick_facts=tick_facts, inbox=inbox)
    return check_entry(repo, eid, clock, store, missing_row_said=missing_row_said, production=production, runs=runs,
                       tick_facts=tick_facts, inbox=inbox, check_round=check_round)
