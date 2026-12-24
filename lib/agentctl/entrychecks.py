# agentctl, part `entrychecks`: the checks of one queued entry: the executor it spawns, joining the queue, running its checks here or remotely
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.core import host_role, spawn_tool
from agentctl.waitingdir import wlog
from agentctl.storetoken import detached_env
from agentctl.checkrun import remote_check, remote_checks_supported, remote_matches
from agentctl.entrylocalchecks import local_entry_checks
from agentctl.runnerwait import RunnerWaitAlert
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, ItemStore, LeaseSet, QueueEntry, TimeSource
from agentctl.clock import wall_sleep


def spawn_executor(repo: str, d: str, eid: str) -> None:
    """`agentctl waiting check <eid>`, detached: the change's checks (check_entry)."""
    spawn_tool(["waiting", "check", eid, "--repo", repo], os.path.join(d, "processor.log"), cwd=repo, env=detached_env(repo))
    wall_sleep(1)  # it takes its tree slot before the next looks  # wall: waits on and times real processes and threads


def checks_here():
    """Whether this machine may run a change's checks itself: the laptop (its tools), never ci-runner (its check trees
    have none of the hook's tools: perl, shellcheck, sbt)."""
    return host_role() != "server"


def run_entry_checks(repo: str, d: str, e: QueueEntry, tree: str, base: str, head: str | None, mode: str, cls: str, log_path: str,
                      clock: TimeSource, st: ItemStore, own: object = None, *, machine: MachineProbe, inbox: InboxSink, leases: LeaseSet):
    """(ok, output, where) of the change's checks: on the CI tier when the repo has the remote check workflow (owner
    decision 1; the reconciler is ci-runner's, the laptop runs no checks since its tick went), else in the tree,
    admitted by the governor. ok None: stalled."""
    got = remote_entry_checks(repo, d, e, tree, base, head, mode, cls, clock, st, own, inbox, leases=leases)
    return got if got is not None else local_entry_checks(st, repo, d, e, tree, base, head, mode, cls, log_path,
                                                                  machine=machine, inbox=inbox, leases=leases, clock=clock)


def remote_entry_checks(repo: Any, d: Any, e: Any, tree: Any, base: Any, head: Any, mode: Any, cls: Any, clock: Any, st: Any,
                        own: Any, inbox: InboxSink, *, leases: LeaseSet) -> Any:
    """run_entry_checks' answer from the CI tier, or None when the checks run here (no remote workflow, or its run gave
    no verdict and this machine may check)."""
    adopted = remote_matches(e, base, head, mode)
    why = "its remote run, adopted" if adopted else "the CI tier (owner decision 1)"
    if not (adopted or remote_checks_supported(tree)):
        return None
    wlog(d, f"{e['id']}: checks on {why}", clock.time())
    ok, out = remote_check(repo, e, base, head, mode, clock, st, own, red=cls == "red",
                           notice=RunnerWaitAlert(st, inbox), leases=leases)
    if ok is not None:
        return ok, out, f"on ci-runner ({why})"
    if not checks_here():
        # NOT CHECKED HERE: ci-runner's check trees are no checking machine (no perl, shellcheck or sbt there; the
        # rate-limit agent's issue, 2026-11-01) -- a remote check without a verdict is no verdict, re-queued as infra
        wlog(d, f"{e['id']}: the remote check gave no verdict ({out.splitlines()[-1] if out else '?'}): re-queued", clock.time())
        return None, out, "on ci-runner (no verdict)"
    wlog(d, f"{e['id']}: the remote check gave no verdict ({out.splitlines()[-1] if out else '?'}): checking here", clock.time())
    return None


