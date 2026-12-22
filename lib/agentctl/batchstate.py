# agentctl, part `batchstate`: the open batch's state acted on: its deadline, then by state -- blocked by the red gate, assembling, checking, pushing
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import machine_state
from agentctl.ports import InboxSink, LeaseSet, RunsReader
from agentctl.batchitem import batch_fail, batch_move
from agentctl.batchpush import push_batch_item
from agentctl.batchprecheck import red_precheck
from agentctl.batchplan import BatchTick
from agentctl.batchstarted import batch_executor_alive
from agentctl.batchassemble import batch_assemble


def batch_state_step(tick: BatchTick, *, production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink, leases: LeaseSet) -> list[str]:
    """What the open batch's state asks for now: its deadline, and then by state -- blocked by the red gate, assembling,
    checking, pushing."""
    repo, d, st, t, it, reds = tick.repo, tick.d, tick.st, tick.t, tick.it, tick.reds
    spec = machine_state("batch", it["state"])
    if t > it["deadline"] and it["state"] != "checking" and it["state"] != "bisecting":
        it = batch_move(st, it, spec.on_deadline, text=f"batch {it['id']}: {it['state']} past its deadline", cause="timeout")
        return [f"batch {it['id']}: deadline -> {it['state']}"]
    state = it["state"]
    if state == "blocked-red":
        if tick.ready:
            batch_move(st, it, "assembling")
            return [f"batch {it['id']}: assembling"]
        return red_precheck(repo, d, st, it, tick.waiting, reds, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases)
    if state == "assembling":
        return batch_assemble(tick, leases=leases)
    if state in ("checking", "bisecting"):
        return batch_executor_alive(tick, lambda it, why: batch_fail(tick.st, tick.d, it, why, inbox=inbox))
    if state == "pushing":
        return [push_batch_item(repo, d, st, it, inbox=inbox, leases=leases)]
    return []
