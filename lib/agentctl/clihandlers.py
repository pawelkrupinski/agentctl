# agentctl, part `clihandlers`: the handler table (the four families' commands by name) and running a command with its inbox
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.conditionregistry import ConditionRegistry
from agentctl.clihandler import Handler
from agentctl.context import Context
from agentctl.cliprocessor import host_processor
from agentctl.clihandlersplain import plain_handlers
from agentctl.clihandlersred import red_handlers
from agentctl.clihandlersstatus import status_handlers
from agentctl.clihandlerslanding import landing_handlers
from agentctl.landworktree import land_in_worktree
from agentctl.invariantinputs import InvariantInputs
from agentctl.clihandlersloop import loop_handlers


def command_handlers(store: Any, registry: ConditionRegistry, ctx: Context, inputs: InvariantInputs) -> dict[str, Handler]:
    """Every command's handler by name: the families', each over the lookups it reads -- the one place the process's
    context is unpacked for them."""
    clock, caches = inputs.clock, ctx.caches
    land_here = partial(land_in_worktree, clock=clock, store=store, code_restart=caches.code_restart,
                        fix_replay_proofs=caches.fix_replay_proofs, machine=ctx.machine, missing_row_said=caches.missing_row_said,
                        never_green_at=caches.never_green_at, production=caches.production, retired=caches.retired,
                        runner=ctx.runner, runs=ctx.runs, tick_facts=caches.tick_facts, inbox=ctx.inbox, leases=ctx.leases)
    return {**plain_handlers(store, clock, ctx.machine, ctx.runner, inbox=ctx.inbox, looks=ctx.caches.main_looks,
                              runs=ctx.runs, leases=ctx.leases),
            **red_handlers(clock, store, registry, identity_known=caches.identity_known, inbox=ctx.inbox, machine=ctx.machine,
                           production=caches.production, runner=ctx.runner, runs=ctx.runs, status_memos=caches.status,
                           tick_facts=caches.tick_facts),
            **loop_handlers(clock, store, registry, inputs, host_processor(clock, store, registry, ctx), runs=ctx.runs,
                            machine=ctx.machine, tick_facts=caches.tick_facts, production=caches.production,
                            ran_at=caches.ran_at, code_restart=caches.code_restart, missing_row_said=caches.missing_row_said,
                            never_green_at=caches.never_green_at, policy_said=caches.policy_said, retired=caches.retired, inbox=ctx.inbox,
                            leases=ctx.leases),
            **landing_handlers(clock, store, code_restart=caches.code_restart, missing_row_said=caches.missing_row_said,
                               never_green_at=caches.never_green_at, retired=caches.retired, runs=ctx.runs,
                               land_here=land_here, inbox=ctx.inbox, leases=ctx.leases),
            **status_handlers(clock, store, inbox=ctx.inbox, identity_known=caches.identity_known, link_reads=caches.link_reads,
                              production=caches.production, runs=ctx.runs, tick_facts=caches.tick_facts, looks=caches.main_looks)}
