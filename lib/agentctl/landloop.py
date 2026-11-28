# agentctl, part `landloop`: `agentctl land`'s rounds and their loop
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import print_error, remote
from agentctl.context import Context
from agentctl.land import LAND_PRECHECK_ROUNDS, LAND_RETRIES, land_lock
from agentctl.landsynced import land_synced
from agentctl.landverdict import PUSH_AGAIN
from agentctl.landpushstep import land_push
from agentctl.landdryprecheck import precheck
from agentctl.landchecks import MAIN_MOVED, land_check_first, land_claims


def land_rounds(repo: str, main_ref: Any, sh: Any, log_path: Any, a: Any, clock: Any, store: Any, *, ctx: Context) -> Any:
    """The direct land's rounds: the long checks outside the landing lock, then the push under it; checked again when
    main moved in between. Returns land's exit code (1, with NOT LANDED printed, when the lock timed out)."""
    a.landed_sha, a.pushed_at, a.waiting = None, None, None
    rc = None
    for round_ in range(LAND_PRECHECK_ROUNDS + 1):
        # The long checks first, WITHOUT the lock (the last round: under it, so a lander always finishes).
        a.prechecked = None
        if round_ < LAND_PRECHECK_ROUNDS:
            rc = precheck(repo, main_ref, sh, log_path, a, clock, store, ctx=ctx)
            if rc is not None:
                break
        with land_lock(repo, clock, store) as held:
            if not held:
                print("NOT LANDED: timed out waiting for the landing lock (another land is running its checks); "
                      "land again.")
                return 1
            rc = land_loop(repo, main_ref, sh, log_path, a, clock, store, ctx=ctx)
        if rc != MAIN_MOVED:
            break
        print_error(f"{remote()}/main moved since the check: checking again on it, outside the lock")
    return rc


def land_loop(repo, main_ref, sh, log_path, a, clock, store, *, ctx):
    for attempt in range(LAND_RETRIES + 1):
        rc, head, reds = land_synced(repo, main_ref, sh, a, clock, store, log_path, ctx=ctx)
        if rc is not None:
            return rc
        rc = land_check_first(repo, main_ref, log_path, a, clock, store, attempt, head, reds, ctx=ctx)
        if rc is not None:
            return rc
        a.prechecked = None  # a retry after a push race checks its new base again
        land_claims(repo, a, head, store, ctx=ctx)
        verdict = land_push(repo, main_ref, log_path, a, clock, store, attempt, head, ctx=ctx)
        if verdict != PUSH_AGAIN:
            return verdict
    return 1
