# agentctl, part `processorawait`: waiting for a queued entry's outcome: the item observed, settled as landed, superseded or rejected
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import machine_state
from agentctl.queueknobs import knob_waiting_timeout
from agentctl.core import print_error
from agentctl.waitingdir import WAITING_BRANCH
from agentctl.store import StoreUnavailable
from agentctl.owned import Owned, backoff
from agentctl.ports import InboxSink, TimeSource
from agentctl.coderestart import restart_if_changed
from agentctl.processorlink import spawn_waiting_processor


def await_entry(repo: str, eid: str, clock: TimeSource, store: Any, restarts: dict[str, Any],
                close: str | None = None, *, inbox: InboxSink) -> tuple[int, str | None, float | None]:
    """Block until the entry lands or is rejected: (rc, landed sha, pushed_at). Restarts a dead processor. OWNED (one
    awaiter per entry; on agentctl's new code it re-execs as `agentctl waiting await <entry>`, which then watches)."""
    own = Owned("await", eid, ["waiting", "await", eid, "--repo", repo] + (["--close", close] if close else []))
    if not own.acquire(clock.time()):
        h = own.holder or {}
        print(f"NOT LANDED (still waiting): entry {eid} is already awaited by pid {h.get('pid')} ({h.get('owner')})")
        return 2, None, None
    try:
        return _await_entry(repo, eid, own, clock, store, restarts, inbox=inbox)
    finally:
        own.release()


def _observe_change(store: Any, eid: str) -> tuple[Any, str]:
    """(the change's item, what it is): the item's state, `not in the store yet`, or `unknown` when the store did not
    answer (a blip: asked again at the next poll, bounded by the await's timeout)."""
    try:
        it = store.item("change", eid)
    except StoreUnavailable as ex:
        return None, f"unknown (the store did not answer: {str(ex)[:80]})"
    return it, it["state"] if it else "not in the store yet"


def _landed_outcome(data: dict[str, Any], it: dict[str, Any]) -> tuple[int, str | None, float | None]:
    sha = data.get("landed_sha") or data.get("tip") or data.get("head")
    print(f"LANDED {sha} (with the {data.get('batch', 1)} change(s) of `{WAITING_BRANCH}`, once main was "
          "green)", flush=True)
    return 0, sha, data.get("pushed_at") or it.get("entered_at")


def _superseded_outcome(data: dict[str, Any]) -> tuple[int, str | None, float | None]:
    """Its newer entry lands the change: exit 0, as its event says (supersede)."""
    why = str(data.get("why") or "")
    print(why if why.startswith("SUPERSEDED") else
          f"SUPERSEDED by {data.get('superseded_by') or 'another entry'}: {why or 'superseded'}", flush=True)
    return 0, None, None


def _rejected_outcome(state: str, data: dict[str, Any]) -> tuple[int, str | None, float | None]:
    """Rejected, cancelled: never hangs a follow."""
    why = str(data.get("why") or state)
    print(why if why.startswith("NOT LANDED") else f"NOT LANDED: {why}", flush=True)
    return 1, None, None


def _settled(it: dict[str, Any]) -> tuple[int, str | None, float | None] | None:
    """The await's outcome once the change landed, was superseded or ended (its line printed), else None."""
    state, data = it["state"], it.get("data") or {}
    if state == "landed":
        return _landed_outcome(data, it)
    if state == "superseded":
        return _superseded_outcome(data)
    return _rejected_outcome(state, data) if machine_state("change", state).terminal else None


def _await_entry(repo: str, eid: str, own: Owned, clock: TimeSource, store: Any,
                 restarts: dict[str, Any], *, inbox: InboxSink) -> tuple[int, str | None, float | None]:
    """The change's STORE ITEM decides (a RemoteStore on the laptop): an entry's JSON is only on the host whose queue
    runs it -- ci-runner's for every change since ONE QUEUE (2026-11-16: `waiting await` on the laptop crashed with
    FileNotFoundError on one)."""
    t0, delays = clock.time(), backoff(15, 60)
    timeout = knob_waiting_timeout()
    said = None
    while True:
        it, state = _observe_change(store, eid)
        outcome = _settled(it) if it else None
        if outcome:
            return outcome
        if state != said:  # what it waits on, said once each time it changes (a store outage is never silent)
            print_error(f"awaiting {eid}: it is {state}")
            said = state
        if clock.time() - t0 > timeout:
            print(f"NOT LANDED (still waiting): entry {eid} is {state} after {int(timeout // 3600)} h; "
                  "`agentctl land status`")
            return 2, None, None
        spawn_waiting_processor(repo)
        restart_if_changed(restarts, [own], inbox=inbox)
        clock.sleep(next(delays))
