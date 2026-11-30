# agentctl, part `redcommands`: `agentctl red <sub>`'s router: the subcommands that name no repo, then the table's handler for the repo they name
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.procrunner import ProcessRunner
from agentctl.caches import StatusMemos
from agentctl.ciruns import CiRuns
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink
from agentctl.redprobe import cmd_red_probe
from agentctl.redleasecmds import red_am_fixer, red_command_repo
from agentctl.redstatus import red_status_text
from agentctl.redsubcommands import red_subcommands


def cmd_red(a: Any, clock: Any, st: Any, registry: Any, *, runner: ProcessRunner, runs: CiRuns, inbox: InboxSink, machine: MachineProbe,
            status_memos: StatusMemos, tick_facts: dict[str, Any], production: dict[str, bool], identity_known: dict[Any, Any]) -> Any:
    if a.rcmd == "am-fixer":
        return red_am_fixer()
    if a.rcmd == "probe":
        return cmd_red_probe(a, clock, runner)
    o_r = red_command_repo(a)
    handlers = red_subcommands(registry, now=clock.time, runs=runs, inbox=inbox, blocker=status_memos.blocker,
                                status_text=lambda store, verbose: red_status_text(
                                    store, verbose, clock=clock, runs=runs, machine=machine, status_memos=status_memos,
                                    tick_facts=tick_facts, production=production, identity_known=identity_known, inbox=inbox))
    return handlers[a.rcmd](a, st, o_r) if a.rcmd in handlers else 2
