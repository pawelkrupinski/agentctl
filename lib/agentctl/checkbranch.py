# agentctl, part `checkbranch`: the check branch's life: named by the mode, pushed with its retries, deleted, and the end of the check (collected, never started, timed out; its run cancelled)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import subprocess
from collections.abc import Callable
from typing import Any
from agentctl.core import git, host_role, print_error, remote
from agentctl.networksignatures import check_push_failure, credential_failure
from agentctl.forge import forge_delete_branch
from agentctl.checkrunjobs import REMOTE_WORKFLOW
from agentctl.checksummary import save_remote
from agentctl.queue import VERIFY_AREAS_MODE, VERIFY_MODE
from agentctl.dispatchrecords import record_dispatch
from agentctl.ports import QueueEntry
from agentctl.dispatchrun import cancel_run


REMOTE_TIMEOUT = 2 * 3600  # s past its push a run may be cancelled -- only when idle REMOTE_IDLE (RUN PROGRESS, below)


REMOTE_IDLE = 30 * 60  # s with no job of the run moving after which a run past REMOTE_TIMEOUT is cancelled


REMOTE_TIMEOUT_MAX = 4 * 3600  # s past its push a run is cancelled however its jobs move


REMOTE_START = 15 * 60  # no run for the pushed branch by then: no verdict (checked locally instead)


def delete_check_branch(o_r: str, branch: str) -> None:
    try:
        forge_delete_branch(o_r, branch)
    except Exception as ex:
        print_error(f"could not delete {branch} ({str(ex)[:120]}): `agentctl sweep` lists it")


def remote_mode_prefix(e: QueueEntry, base: str, mode: str) -> str:
    """The check branch's mode prefix (remote_check): `fast-`, `verify-<full base sha>-` (`verifyareas-...`: with the
    area tests) or none."""
    if mode == "--fast-only":
        return "fast-"
    if mode == VERIFY_MODE:  # MODULE OVERLAP (queue.py): the area tests too, on a share script naming the mode
        return f"{VERIFY_AREAS_MODE if e.get('verify_areas') else 'verify'}-{e.get('full_base') or base}-"
    return ""


# THE CHECK BRANCH'S PUSH RIDES OUT A BLIP (2026-11-17: deploy-speed and ref-scrapers were re-queued "its checks
# stalled (on ci-runner (no verdict))" 13 s into a round -- GitHub's activity log shows no check/ branch created then,
# so the push itself failed -- and each lost 20 min to the infra backoff and the check-slot queue behind it): a failed
# push is tried again CHECK_PUSH_DELAYS apart before the round gives up, and what git said reaches the re-queue.
CHECK_PUSH_DELAYS = (5, 20)


def check_branch_push(repo: str, head: str | None, branch: str, sleep: Callable[[float], None]) -> "subprocess.CompletedProcess[str]":
    """git push of head to the check branch, tried again through a transient failure; the last result."""
    for delay in CHECK_PUSH_DELAYS:
        r = _push_to_check_branch(repo, head, branch)
        if r.returncode == 0 or credential_failure(r.stderr):  # no wait brings a credential back
            return r
        print_error(f"push of {branch} failed ({(r.stderr or '').strip()[:160]}): again in {delay} s")
        sleep(delay)
    return _push_to_check_branch(repo, head, branch)  # the last try: its result is the answer, whatever it is


def _push_to_check_branch(repo: str, head: str | None, branch: str) -> "subprocess.CompletedProcess[str]":
    return git(repo, "push", "--quiet", "--force", remote(), f"{head}:refs/heads/{branch}", check=False)


def remote_check_pushed(repo: str, e: Any, base: str, head: str | None, mode: Any, clock: Any, st: Any, d: str | None, red: bool) -> tuple[Any, Any]:
    """(the new remote record, None) once the check branch of entry e is pushed and saved with its owner recorded; (None,
    (None, why)) when the push failed (no verdict: the caller checks locally)."""
    # the branch NAMES the hook's mode for precommit-check.yml: check/fast-<id> runs `--fast-only` (the batch's
    # combined check, as on the laptop), check/verify-<full base sha>-<id> `--verify-only <full base>..HEAD` (a
    # change's combined tree, queue.py's THE RULE), any other check/<id> `--checks-only`. A gate-red fix's (`red`)
    # starts check/red-: its jobs ask for movies-check-red-fix, the check lane ci-runner's scheduler serves first
    # (movies runner_scheduler.py CHECK_LANES; 2026-11-17, a red fix still checking 41 min after it was queued)
    branch = f"check/{'red-' if red else ''}{remote_mode_prefix(e, base, mode)}{e['id']}"
    r = check_branch_push(repo, head, branch, clock.sleep)
    if r.returncode != 0:
        return None, (None, check_push_failure(branch, r.stderr, host_role()))
    pushed_at = clock.time()
    rem = {"branch": branch, "head": e.get("head"), "base": base, "tip": head, "mode": mode, "run": None,
           "pushed_at": pushed_at, "status": None}
    save_remote(d, e, rem, st)
    try:
        record_dispatch(branch=branch, workflow=REMOTE_WORKFLOW, worktree=e.get("worktree"), sha=head,
                        agent="land queue", pid=os.getpid(), purpose=f"pre-commit check of queue entry {e['id']}", now=pushed_at)
    except (Exception, SystemExit) as ex:
        print_error(f"remote check of {e['id']}: owner not recorded ({str(ex)[:120]})")
    return rem, None


def remote_check_decided(o_r: str, e: Any, rem: Any, clock: Any, st: Any, d: str | None) -> tuple[bool, str] | tuple[None, str] | None:
    """(ok, output) once the remote check is over -- collected, never started in REMOTE_START, or timed out -- the check
    branch deleted; None while it runs."""
    if rem.get("status"):
        if rem.get("ghost"):
            cancel_run(o_r, rem["run"], "a ghost run: no runner scheduler can see it")
        rem["collected_at"] = clock.time()
        save_remote(d, e, rem, st)
        delete_check_branch(o_r, rem["branch"])
        if rem["status"] in ("success", "failure"):
            return rem["status"] == "success", rem["out"]
        return None, rem["out"]
    why = remote_check_stuck(o_r, rem, clock)
    if why is None:
        return None
    rem.update(status="abandoned", collected_at=clock.time())
    save_remote(d, e, rem, st)
    delete_check_branch(o_r, rem["branch"])
    return None, why


def remote_check_stuck(o_r: str, rem: Any, clock: Any) -> str | None:
    """Why the remote check is given up -- no run started in REMOTE_START, or undecided past the timeouts (its run
    cancelled) -- or None while it may run on."""
    age = clock.time() - rem["pushed_at"]
    if rem.get("run") is None and age > REMOTE_START:
        return f"no {REMOTE_WORKFLOW} run started for {rem['branch']} in {REMOTE_START // 60} min"
    idle = clock.time() - float(rem.get("progress_at") or rem["pushed_at"])
    if age > REMOTE_TIMEOUT_MAX or (age > REMOTE_TIMEOUT and idle > REMOTE_IDLE):
        cancel_run(o_r, rem["run"], "the remote check timed out")
        return (f"{REMOTE_WORKFLOW} run {rem['run']} undecided after {int(age // 60)} min, "
                f"no progress for {int(idle // 60)} min")
    return None
