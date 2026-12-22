# agentctl, part `queuefollow`: what follows a queued change: the fast precheck started beside it, and the wait for its verdict
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from typing import IO, Any, Callable
import os
import subprocess
import sys
import time
from agentctl.ports import Item, ItemStore, TimeSource
from agentctl.statemachines import MACHINES, StaleVersion, machine_state, update_fresh
from agentctl.queueknobs import knob_fixer_land_wait
from agentctl.core import git, git_ok, remote
from agentctl.agewords import fmt_age
from agentctl.store import StoreUnavailable
from agentctl.owned import backoff
from agentctl.selfcode import TOOL_PATH
from agentctl.queueknobs import knob_note_precheck_wait
from agentctl.core import print_error, spawn_detached
from agentctl.paths import scratch
from agentctl.queuesubmit import take_delivery


FIXER_LAND_POLL = (15, 60)  # s: the await's backoff, first and cap


def change_decided(state: str):
    """Whether `state` is a terminal state of the change machine (an awaiter's `unread` or a store blip is not)."""
    return state in MACHINES["change"] and MACHINES["change"][state].terminal


def landed_sha_of(eid: str, data: dict[str, Any]):
    return data.get("tip") or next(iter(data.get("landed_commits") or {}), "") or data.get("head")


def _change_or_blip(store: Any, eid: Any) -> Any:
    """(the change's item, None), or (None, why) when the store did not answer."""
    try:
        return store.item("change", eid), None
    except StoreUnavailable as e:
        return None, f"the store did not answer ({str(e)[:80]})"


def await_verdict(eid: str, bound: float, clock: TimeSource, store: ItemStore) -> tuple[str, dict[str, Any], float]:
    """Block until queued change eid is decided (its store item; through a store blip, asked again), at most `bound` s:
    (state, its item's data, seconds waited); state `landed`, another terminal state, or the last open one read."""
    t0, delays = clock.time(), backoff(*FIXER_LAND_POLL)
    state, data = "unread", {}
    while True:
        it, blip = _change_or_blip(store, eid)
        state = blip or state
        if it:
            state, data = it["state"], it.get("data") or {}
            if machine_state("change", state).terminal:
                take_delivery(it, store)
                return state, data, clock.time() - t0
        if clock.time() - t0 >= bound:
            return state, data, clock.time() - t0
        clock.sleep(next(delays))


def verdict_still_holds(repo: str, main_ref: str, it: Item) -> bool:
    """Whether rejected change item `it` may be replayed to a new `land --until-done` instead of being checked again
    (A VERDICT IS DURABLE, below): nobody has taken delivery of it yet (take_delivery) AND main is still the main it
    was decided on (`decided_on`). Main moved, the verdict said already, or no base recorded: it no longer holds."""
    data = it.get("data") or {}
    if data.get("delivered_at") or not data.get("decided_on"):
        return False
    git(repo, "fetch", "--quiet", remote(), "main", check=False)
    return git_ok(repo, "rev-parse", "--verify", "-q", main_ref) \
        and git(repo, "rev-parse", main_ref).strip() == data["decided_on"]


def await_queued(eid: str, clock: TimeSource, store: ItemStore):
    """Block until queued change eid is decided, bounded by FIXER_LAND_WAIT: LANDED <sha> (0), NOT LANDED: <why> (1),
    or NOT LANDED (still queued) (1)."""
    state, data, waited = await_verdict(eid, knob_fixer_land_wait(), clock, store)
    if state == "landed":
        print(f"LANDED {landed_sha_of(eid, data)} (queued {eid})", flush=True)
        return 0
    if change_decided(state):
        why = str(data.get("why") or f"{eid} {state}")
        print(why if why.startswith("NOT LANDED") else f"NOT LANDED: {why}", flush=True)
        return 1
    print(f"NOT LANDED (still queued): {eid} is {state} after {fmt_age(waited)}; it stays queued as "
          "its red's fix (the red machine verifies it once it lands) -- `agentctl land status`", flush=True)
    return 1


# THE FAST PRECHECK (review 2026-11-06 P1; the owner, 11-06: "landing must not take significantly longer"): a repository
# with an executable scripts/land-precheck (movies: the rebase dry run, the hook's commit-rule and linter checks, the
# registry's lints, ~20-60 s warm) has it run ALONGSIDE the queue, never before it: land prints QUEUED as fast as ever,
# and a refusal (exit 1) cancels the queued change and puts NOT LANDED in the inbox, minutes before the landing check
# would have, sparing that check. Exit 0 or 2 (could not check) leaves the change to the landing check.
# `land --no-fast-precheck` starts none.
FAST_PRECHECK = "scripts/land-precheck"


FAST_PRECHECK_BOUND = 900


def fast_precheck_spawn(argv: list[str], *, cwd: str, stdin: int, stdout: IO[str], stderr: int, start_new_session: bool) -> subprocess.Popen[Any]:
    return spawn_detached(argv, cwd=cwd, stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=start_new_session)


def start_fast_precheck(repo: str, main_ref: str, head: str, eid: str, a: argparse.Namespace):
    """Start the precheck of queued change `eid` beside the queue; prints one line saying so."""
    if getattr(a, "no_fast_precheck", False) or not os.access(os.path.join(repo, FAST_PRECHECK), os.X_OK):
        return
    base = git(repo, "rev-parse", main_ref).strip()
    log = os.path.join(scratch(), f"agentctl-precheck-{eid}.log")
    try:
        with open(log, "w") as logf:
            fast_precheck_spawn([sys.executable, TOOL_PATH, "land-precheck", eid, "--repo", repo, "--base", base,
                                 "--head", head], cwd=repo, stdin=subprocess.DEVNULL, stdout=logf,
                                stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        print_error(f"fast precheck not started ({e}); the landing check judges the change")
        return
    print(f"fast precheck of {eid} running alongside the queue ({FAST_PRECHECK}; log {log}): a refusal cancels it "
          "with NOT LANDED in `agentctl inbox`", flush=True)


def precheck_outcome(rc: int | None, out: str | None):
    """(outcome, the refusing step) of a fast precheck: passed (exit 0) / refused (1) / unchecked (2: a step could not
    run, or ended at its bound -- never `passed`), its `PRECHECK ...` line."""
    lines = (out or "").splitlines()
    last = next((l for l in reversed(lines) if l.startswith("PRECHECK ")), None)
    outcome = "refused" if rc == 1 else "passed" if rc == 0 else "unchecked"
    return outcome, (last or "")[:200] if outcome == "refused" else None


# THE PRECHECK IS NOTED THROUGH A BLIP (2026-11-17: the first live landing records carried no precheck_s -- deploy-nix's
# note died on one `POST /v1/store/item: timed out`, and a change submitted through the outbox has no item yet when its
# 60-s precheck ends): an unreachable store or a missing item is tried again, NOTE_PRECHECK_DELAYS apart.
NOTE_PRECHECK_DELAYS = (5, 15, 30, 60)


def _note_precheck_once(store: Any, eid: Any, rec: Any) -> Any:
    """(True, "") when `rec` was merged onto change eid's item, else (False, why not)."""
    try:  # a compare-and-set: the reconciler may move the item meanwhile
        if update_fresh(store, "change", eid, lambda _it: rec) is None:
            return False, "its item does not exist"
        return True, ""
    except StaleVersion:
        return False, "its item kept moving"
    except (Exception, SystemExit) as e:
        return False, str(e)[:120]


def _precheck_delays(cap: float) -> list[float]:
    """The retry waits of NOTE_PRECHECK_DELAYS that fit in `cap` seconds together."""
    delays: list[float] = []
    for d in NOTE_PRECHECK_DELAYS:
        if sum(delays) + d <= cap:
            delays.append(d)
    return delays


def note_precheck(eid: str, secs: float, rc: int | None, out: str | None, store: ItemStore, sleep: Callable[[float], None] = time.sleep, log: str | None = None):  # wall: waits on and times real processes and threads
    """The precheck's duration and outcome on its change item (`precheck`: the landing record's precheck_* fields),
    before a refusal cancels it; never fatal."""
    outcome, step = precheck_outcome(rc, out)
    rec = {"precheck": {"duration_s": round(secs, 1), "outcome": outcome, **({"step": step} if step else {}),
                           **({"log": log} if log else {})}}
    delays = _precheck_delays(knob_note_precheck_wait())
    done, why = _note_precheck_once(store, eid, rec)
    for delay in delays:
        if done:
            return True
        sleep(delay)
        done, why = _note_precheck_once(store, eid, rec)
    if done:
        return True
    if why != "its item does not exist":  # no item: a change the store never held (a fixer's own land) -- nothing to say
        print_error(f"the precheck of {eid} could not be noted on its item ({why})")
    return False
