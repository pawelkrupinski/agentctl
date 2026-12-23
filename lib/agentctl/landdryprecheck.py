# agentctl, part `landdryprecheck`: before the landing lock, sync and the hook's dry run
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from typing import Any
from agentctl.core import git, remote
from agentctl.repos import precheck_hook, waiting_supported
from agentctl.waiting import must_wait, waiting_commits
from agentctl.landsync import sync
from agentctl.landchecks import classed_dry_run
from agentctl.redgatereds import gate_reds
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, ItemStore, LandShell, LeaseSet, RunsReader, TimeSource


def precheck(repo: str, main_ref: str, sh: LandShell, log_path: str, a: argparse.Namespace, clock: TimeSource, store: ItemStore, *,
             fix_replay_proofs: dict[Any, Any], leases: LeaseSet, machine: MachineProbe, missing_row_said: set[str], never_green_at: dict[Any, Any], production: dict[str, bool], retired: dict[Any, Any], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> int | None:
    """Before the lock: sync and the hook's dry run (the long part). None when land goes on to the lock (with
    a.prechecked = (head, base) when the dry run passed there), else land's rc."""
    rc, head = sync(repo, main_ref, sh, clock, store, a, fix_replay_proofs)
    if rc is not None:
        return rc
    assert head is not None  # sync answers no head only with a decided rc
    hook = precheck_hook(repo)
    if not hook:
        return None
    # The change's OWN checks first, red main or green (the owner, 2026-10-27: "once the checks are done but build is
    # red, merge to waiting"): main red and the change one that must wait, without the gate (--checks-only), since it
    # will join `waiting` and land with the batch at green.
    reds = gate_reds(repo, runs=runs, missing_row_said=missing_row_said, now=clock.time()) if waiting_supported(repo) else set()
    commits = waiting_commits(repo, f"{remote()}/main", head)
    joining = bool(reds) and must_wait(repo, commits, reds, store, tick_facts=tick_facts, runs=runs, production=production, inbox=inbox)
    rc = classed_dry_run(repo, hook, head, commits, reds, log_path, "before the lock", clock, store,
                         "--checks-only" if joining else "--range", a=a, fix_replay_proofs=fix_replay_proofs, machine=machine,
                         missing_row_said=missing_row_said, never_green_at=never_green_at, production=production,
                         retired=retired, runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases)
    if rc is not None:
        return rc
    a.prechecked = (head, git(repo, "rev-parse", main_ref).strip())
    return None
