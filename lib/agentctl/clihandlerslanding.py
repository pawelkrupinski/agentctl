# agentctl, part `clihandlerslanding`: the handler table's landing family: the commands that land, wait on and explain CI (land, land-precheck, ci-why, wait, status, store, decide)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.clock import Clock
from agentctl.clihandler import Handler, with_store
from agentctl.context import Context
from agentctl.ask import cmd_decide
from agentctl.ciwhycmd import cmd_ci_why
from agentctl.statuspage import cmd_status
from agentctl.storecmd import cmd_store
from agentctl.landprecheck import cmd_land_precheck
from agentctl.slots import cmd_land
from agentctl.waitcmd import cmd_wait


def landing_handlers(clock: Clock, store: Any, ctx: Context) -> dict[str, Handler]:
    """The commands of the landing family, by name, with the clock, store and context they read."""
    return {"land": lambda a: cmd_land(a, clock, store, code_restart=ctx.caches.code_restart, fix_replay_proofs=ctx.caches.fix_replay_proofs, machine=ctx.machine, missing_row_said=ctx.caches.missing_row_said, never_green_at=ctx.caches.never_green_at, production=ctx.caches.production, retired=ctx.caches.retired, runner=ctx.runner, runs=ctx.runs, tick_facts=ctx.caches.tick_facts),
            "land-precheck": with_store(partial(cmd_land_precheck, clock=ctx.clock, missing_row_said=ctx.caches.missing_row_said, runs=ctx.runs), store),
            "ci-why": with_store(partial(cmd_ci_why, runs=ctx.runs, clock=ctx.clock, retired=ctx.caches.retired,
                                           missing_row_said=ctx.caches.missing_row_said, never_green_at=ctx.caches.never_green_at), store), "wait": lambda a: cmd_wait(a, ctx.caches.code_restart),
            "status": with_store(partial(cmd_status, clock=ctx.clock, runs=ctx.runs, tick_facts=ctx.caches.tick_facts, production=ctx.caches.production, identity_known=ctx.caches.identity_known), store), "store": lambda a: cmd_store(a, runs=ctx.runs, link_reads=ctx.caches.link_reads),
            "decide": with_store(partial(cmd_decide, runs=ctx.runs), store)}
