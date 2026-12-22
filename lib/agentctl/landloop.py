# agentctl, part `landloop`: `agentctl land`'s rounds and their loop
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from typing import Any, Callable
from agentctl.core import print_error, remote
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, ItemStore, LandShell, LeaseSet, RunsReader, TimeSource
from agentctl.land import land_lock
from agentctl.landverdict import PUSH_AGAIN
from agentctl.landpushstep import land_push
from agentctl.landsynced import land_synced
from agentctl.landchecks import MAIN_MOVED, land_check_first, land_claims
from agentctl.landdryprecheck import precheck
from agentctl.landpatterns import LAND_PRECHECK_ROUNDS, LAND_RETRIES


def land_rounds(repo: str, a: argparse.Namespace, clock: TimeSource, store: ItemStore, landing_step: Callable[[Callable[..., int | str | None]], int | str | None], *, leases: LeaseSet) -> int | str | None:
    """The direct land's rounds: the long checks outside the landing lock (precheck), then the push under it
    (land_loop); checked again when main moved in between. `landing_step(step)` runs one of them over this land's
    arguments (landworktree.land_in_worktree). Returns land's exit code (1, with NOT LANDED printed, when the lock timed
    out)."""
    a.landed_sha, a.pushed_at, a.waiting = None, None, None
    rc = None
    for round_ in range(LAND_PRECHECK_ROUNDS + 1):
        # The long checks first, WITHOUT the lock (the last round: under it, so a lander always finishes).
        a.prechecked = None
        if round_ < LAND_PRECHECK_ROUNDS:
            rc = landing_step(precheck)
            if rc is not None:
                break
        with land_lock(repo, clock, store, leases=leases) as held:
            if not held:
                print("NOT LANDED: timed out waiting for the landing lock (another land is running its checks); "
                      "land again.")
                return 1
            rc = landing_step(land_loop)
        if rc != MAIN_MOVED:
            break
        print_error(f"{remote()}/main moved since the check: checking again on it, outside the lock")
    return rc


def land_loop(repo: str, main_ref: str, sh: LandShell, log_path: str, a: argparse.Namespace, clock: TimeSource, store: ItemStore, *,
              fix_replay_proofs: dict[Any, Any], leases: LeaseSet, machine: MachineProbe, missing_row_said: set[str], never_green_at: dict[Any, Any], production: dict[str, bool], retired: dict[Any, Any], runs: RunsReader, tick_facts: dict[str, Any], inbox: InboxSink) -> int | str | None:
    for attempt in range(LAND_RETRIES + 1):
        rc, head, reds = land_synced(repo, main_ref, sh, a, clock, store, log_path, fix_replay_proofs=fix_replay_proofs, missing_row_said=missing_row_said, production=production, runs=runs, tick_facts=tick_facts, inbox=inbox, leases=leases)
        if rc is not None:
            return rc
        if head is None:
            raise RuntimeError("land_synced answered neither an exit code nor a head")
        rc = land_check_first(repo, main_ref, log_path, a, clock, store, attempt, head, reds, fix_replay_proofs=fix_replay_proofs, leases=leases, machine=machine, missing_row_said=missing_row_said, never_green_at=never_green_at, production=production, retired=retired, runs=runs, tick_facts=tick_facts, inbox=inbox)
        if rc is not None:
            return rc
        a.prechecked = None  # a retry after a push race checks its new base again
        land_claims(repo, a, head, store, runs=runs, inbox=inbox)
        verdict = land_push(repo, main_ref, log_path, a, clock, store, attempt, head, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs, leases=leases)
        if verdict != PUSH_AGAIN:
            return verdict
    return 1
