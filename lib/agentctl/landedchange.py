# agentctl, part `landedchange`: the queue's landed changes: which open changes already reached main (closed), the stranded ones, and the migration of a local queue
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statemachines import StaleVersion, TerminalState, machine_state, open_items
from agentctl.queueknobs import knob_landed_look
from agentctl.core import remote
from agentctl.ports import ItemStore
from agentctl.waitingdir import ChangeRecords, entry_final
from agentctl.onmain import LandState, UNKNOWN, landed_state
from agentctl.waiting import already_landed
from agentctl.gitrepo import commit_known


def change_state(repo: str, head: str | None, commits: list[str] | None = None) -> LandState:
    """The LandState of the change at head against origin's main: its commits (the entry's, when it lists them) count
    from the first one's parent, and `via` is the main commit carrying it. A change without a head is UNKNOWN."""
    if not head:
        return LandState(UNKNOWN)
    after = f"{commits[0]}^" if commits and commit_known(repo, f"{commits[0]}^") else None
    return landed_state(repo, f"refs/remotes/{remote()}/main", head, after=after, with_via=True)


def landed_look_due(cid: str, t: float, looked: dict[str, float]) -> bool:
    """Whether change cid is due a look on main at t (marked looked: `looked`, the process's Caches.landed_looked)."""
    if t - looked.get(cid, 0) < knob_landed_look():
        return False
    looked[cid] = t
    return True


def close_item_landed(st: ItemStore, cid: str, why: str, via: str | None = None) -> bool:
    """The store's change item cid, unless terminal (or missing), LANDED with an event saying why; via (the main
    commit carrying it) is its landed sha, which await_entry watches. True when moved."""
    it = st.item("change", cid)
    if not it or machine_state("change", it["state"]).terminal:
        return False
    try:
        st.transition("change", cid, "landed", it["version"], data={"why": why, **({"landed_sha": via} if via else {})},
                      event={"cause": "landed", "text": f"LANDED {cid}: {why}", "refs": {"entry": cid}})
        return True
    except (StaleVersion, TerminalState):
        return False


def _close_landed_entries(repo: Any, st: Any, d: Any, t: Any, did: list[str], looked: dict[str, float]) -> set[str]:
    """The queue entries of d on main by content close as LANDED (lines to did); the ids of the open ones the entries
    cover, whose store items are not looked at again."""
    carried: set[str] = set()
    for e in _open_entries(st, d):
        carried.add(e["id"])
        state = change_state(repo, e.get("head"), e.get("commits")) if landed_look_due(e["id"], t, looked) else None
        if state and state.landed:  # unknown (this clone lacks the head): stays open, looked at again next interval
            already_landed(st, d, e, state.via)
            did.append(f"{e['id']}: its commits are on main (by content): landed")
            carried.discard(e["id"])
    return carried


def _open_entries(st: Any, d: Any) -> list[Any]:
    """The entries of d that are neither final nor pushing: the ones that can still land."""
    return [e for e in (ChangeRecords(st, d).every() if d else []) if not (entry_final(e.get("status")) or e.get("status") == "pushing")]


def close_landed_changes(repo: Any, clock: Any, store: Any, d: Any = None, *, looked: dict[str, float]) -> Any:
    """Every open change whose commits are on main by content closes as LANDED: the queue entries of d (with their
    items), then the store's other open items (by their head). Returns what it did."""
    st, t = store, clock.time()
    did: list[str] = []
    carried = _close_landed_entries(repo, st, d, t, did, looked)
    for it in open_items(st, "change"):
        if it["state"] == "pushing" or it["id"] in carried:
            continue
        if not landed_look_due(it["id"], t, looked):
            continue
        state = change_state(repo, (it.get("data") or {}).get("head"))
        if state.landed and close_item_landed(st, it["id"], "its commits are on main (by content)", state.via):
            did.append(f"{it['id']}: its commits are on main (by content): landed")
    return did


