# agentctl, part `checkrun`: the remote check: a change's check run on CI from a check branch, polled to its verdict
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable
from agentctl.ports import ItemStore, LeaseSet, QueueEntry, TimeSource
from agentctl.core import print_error, path_exists
from agentctl.repos import slug
from agentctl.waitingdir import waiting_state, wlog
from agentctl.owned import backoff
from agentctl.checkrunjobs import REMOTE_WORKFLOW
from agentctl.leases import LeaseLost
from agentctl.checkpoll import remote_check_polled
from agentctl.checkbranch import remote_check_decided, remote_check_pushed


def remote_checks_supported(tree: str) -> bool:
    return path_exists(os.path.join(tree, ".github", "workflows", REMOTE_WORKFLOW))


def remote_matches(e: QueueEntry, base: str, head: str | None, mode: str) -> dict[str, Any] | None:
    """The entry's recorded remote check, when it is the check of exactly this tip on this base in this mode."""
    rem = e.get("remote") or {}
    if rem.get("tip") == head and rem.get("base") == base and rem.get("mode") == mode and rem.get("head") == e.get("head") \
            and rem.get("status") not in ("cancelled", "skipped", "abandoned"):
        return rem
    return None


# A DECIDED RUN IS SEEN WITHIN REMOTE_POLL_CAP (2026-11-21: in 11-19..21 a round's verdict came a mean 1.4 min, p90 3 min,
# after its run's last job ended -- the poll had backed off to every 120 s; ~1 min a round, at ~2 rounds a landing).
# Every read is a conditional GET (forge.py): a poll that finds nothing changed is a 304, free of the App's quota.
REMOTE_POLL_CAP = 30  # s


def remote_check(repo: str, e: QueueEntry, base: str, head: str | None, mode: str, clock: TimeSource, st: ItemStore, own: object = None,
                 red: bool = False, notice: Callable[[str, dict[str, Any], float], None] | None = None, *,
                 leases: LeaseSet) -> tuple[bool, str] | tuple[None, str]:
    """(ok, output) of the change's checks on ci-runner; ok None when no verdict came (the caller checks locally).
    The run belongs to the ENTRY, not to this process: its record (`remote` in the entry) is saved the moment the branch is
    pushed and again when the run is found, so a checker that dies or is replaced mid-wait strands nothing -- the next one
    ADOPTS the run (no new push, no new run) and the processor re-derives its state from GitHub every cycle. Its time
    bounds count from the push, not from this process's start."""
    o_r = slug(repo)
    d = entry_dir(repo)
    rem, failed = remote_check_started(repo, e, base, head, mode, clock, st, d, red)
    if failed:
        return failed
    delays = backoff(15, REMOTE_POLL_CAP)
    while True:
        rem = remote_check_polled(o_r, e, rem, clock, st, d, notice)
        lost = remote_check_beat(e, rem, clock, leases)
        if lost:
            return lost
        verdict = remote_check_decided(o_r, e, rem, clock, st, d)
        if verdict:
            return verdict
        clock.sleep(next(delays))


def entry_dir(repo: str) -> str | None:
    """The waiting directory of repo's queue, or None when it cannot be found."""
    try:
        return waiting_state(repo)[0]
    except (Exception, SystemExit):
        return None


def remote_check_started(repo: str, e: Any, base: str, head: str | None, mode: Any, clock: Any, st: Any, d: str | None, red: bool) -> tuple[Any, Any]:
    """(the remote record, None): the one the entry's check already has (adopted) or the check branch just pushed; (None,
    (None, why)) when the push failed (no verdict: the caller checks locally)."""
    rem = remote_matches(e, base, head, mode)
    if rem and d:
        wlog(d, f"{e['id']}: adopting its remote check (run {rem.get('run') or 'not found yet'}, pushed "
                f"{int((clock.time() - rem['pushed_at']) // 60)} min ago)", clock.time())
    return (rem, None) if rem else remote_check_pushed(repo, e, base, head, mode, clock, st, d, red)


def remote_check_beat(e: Any, rem: Any, clock: Any, leases: LeaseSet) -> tuple[None, str] | None:
    """None while this checker holds its lease (the CI run is the check's work: its status, and while it runs the minute,
    is the progress mark); else (None, why), a new checker adopts its run."""
    try:
        leases.beat(f"remote:{rem.get('run')}:{rem.get('status') or rem.get('run_status') or 'pending'}:"
                  f"{int(clock.time() // 60)}")
    except LeaseLost as ex:
        print_error(f"remote check of {e['id']}: {ex}; a new checker adopts its run")
        return None, str(ex)
    return None


