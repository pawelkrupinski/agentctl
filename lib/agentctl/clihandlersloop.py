# agentctl, part `clihandlersloop`: the handler table's loop family: the commands that run or watch the server's loops (the reds, recovery, the watchdog, the tick, waiting, watch)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.conditionregistry import ConditionRegistry
from agentctl.clock import Clock
from agentctl.clihandler import Handler
from agentctl.context import Context
from agentctl.invariantinputs import InvariantInputs
from agentctl.recovery import cmd_recover
from agentctl.watchdog import cmd_watchdog
from agentctl.redcommands import cmd_red
from agentctl.tickloop import cmd_waiting
from agentctl.tickcmd import cmd_tick
from agentctl.watchcmd import cmd_watch


def loop_handlers(clock: Clock, store: Any, registry: ConditionRegistry, ctx: Context,
                  inputs: InvariantInputs) -> dict[str, Handler]:
    """The commands of the loop family, by name, with the clock, store, registry, context and invariant inputs they read."""
    return {"red": lambda a: cmd_red(a, clock, store, registry, runner=ctx.runner, runs=ctx.runs, inbox=ctx.inbox, machine=ctx.machine, status_memos=ctx.caches.status, tick_facts=ctx.caches.tick_facts, production=ctx.caches.production, identity_known=ctx.caches.identity_known), "recover": lambda a: cmd_recover(a, store, registry),
            "watchdog": lambda a: cmd_watchdog(a, registry, inputs),
            "tick": lambda a: cmd_tick(a, clock, store, registry, ctx=ctx),
            "waiting": lambda a: cmd_waiting(a, clock, store, registry, ctx=ctx),
            "watch": lambda a: cmd_watch(a, clock, store, code_restart=ctx.caches.code_restart, missing_row_said=ctx.caches.missing_row_said, never_green_at=ctx.caches.never_green_at, retired=ctx.caches.retired, runs=ctx.runs)}
