# agentctl, part `gatecycle`: one gate publish: the gate read once, the red tick on that snapshot, the summary line, the branch reds settled and routed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.conditionregistry import ConditionRegistry
from agentctl.tickknobs import knob_assign_bound
from agentctl.core import print_error, run_bounded
from agentctl.repos import slug
from agentctl.gatesummary import publish_gate_summary
from agentctl.context import Context
from agentctl.cireport import ci_why
from agentctl.redtickrun import red_tick_repo
from agentctl.branches import settle_and_route_branch_reds
from agentctl.gatesnapshot import gate_snapshot


def gate_publish_cycle(repo: str, store: Any, registry: ConditionRegistry, *, ctx: Context) -> None:
    """One publish: the gate read once, the red tick on that snapshot, the summary line published, the branch reds
    settled and routed."""
    try:
        o_r = slug(repo)
        snap = gate_snapshot(o_r, repo, store, ctx=ctx)
        # THE RED TICK ON THIS SNAPSHOT before its line is published: every red it shows is an item, offered or
        # held (never NOBODY). Bounded: a dispatch's worktree checkout finishes on the tick's own thread
        if not run_bounded("red-tick", lambda: red_tick_repo(repo, store, registry, snap, ctx=ctx), knob_assign_bound(),
                           ctx.caches.bounded):
            print_error("red tick: still running; the gate line is published meanwhile")
        _red, line = ci_why(o_r, summary=True, snap=snap, repo=repo, store=store, runs=ctx.runs, clock=ctx.clock, retired=ctx.caches.retired,
                           missing_row_said=ctx.caches.missing_row_said, never_green_at=ctx.caches.never_green_at)
        publish_gate_summary(o_r, line.splitlines()[-1], epoch=snap["at"])
    except (Exception, SystemExit) as e:
        print_error(f"gate summary: skipped ({str(e).replace('agentctl: ', '')[:200]})")
        return
    settle_and_route_branch_reds(o_r, snap, store)
