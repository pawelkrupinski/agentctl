# agentctl, part `checkhook`: the hook's checks over a change in its check round: the mode and class they run in, their outcome
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, NamedTuple
from agentctl.repos import precheck_hook, waiting_supported
from agentctl.waiting import must_wait
from agentctl.govclass import gov_class_of
from agentctl.entrychecks import run_entry_checks
from agentctl.redgatereds import gate_reds
from agentctl.checkmode import check_mode
from agentctl.checkoutcome import judge_check_failure, requeued_for_infra
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, LeaseSet, RunsReader, TimeSource


class HookChecks(NamedTuple):
    """The hook's checks over the change: the round's exit code when it ended here (else None), where they ran, the red
    they failed only as its base fails (if any) and the hook mode they ran in."""
    done: int | None
    where: str
    known_red: Any
    mode: str


def run_round_checks(st: Any, repo: str, d: str, e: dict[str, Any], tree: Any, base: str, head: str, adopted: dict[str, Any],
                commits: Any, clock: TimeSource, own: Any, *, machine: MachineProbe, missing_row_said: set[str], production: dict[str, bool], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink, leases: LeaseSet) -> HookChecks:
    """The hook's checks over the change, in the mode and governor class the gate's reds and its commits give. An infra
    failure (stalled, network, laptop, time cap) requeues."""
    now = clock.time()
    reds = gate_reds(repo, runs=runs, missing_row_said=missing_row_said, now=now) if waiting_supported(repo) else set()
    hook = precheck_hook(repo)
    mode = check_mode(d, e, tree, base, head, adopted, bool(reds) and must_wait(repo, commits, reds, st, tick_facts=tick_facts, runs=runs, production=production, inbox=inbox) is not None, hook, now)
    if not hook:
        return HookChecks(None, "no hook", None, mode)
    ok, out, where = run_entry_checks(repo, d, e, tree, base, head, mode, gov_class_of(repo, commits, reds, tick_facts=tick_facts, runs=runs, production=production, inbox=inbox),
                                       os.path.join(d, f"check-{e['id']}"), clock, st, own, machine=machine, inbox=inbox, leases=leases)
    if requeued_for_infra(st, repo, d, e, ok, out, where, clock, inbox=inbox):
        return HookChecks(0, where, None, mode)
    if ok:
        return HookChecks(None, where, None, mode)
    return HookChecks(*judge_check_failure(st, repo, d, e, tree, base, out, where, clock.time(), runs=runs), mode)
