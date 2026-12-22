# agentctl, part `branchsettle`: branch reds closed, reopened or retired against the snapshot
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import cast
from agentctl.statefile import unlink_file
from agentctl.branchreds import routed_path
from agentctl.runowners import owner_text
from agentctl.orphansweep import branch_red_id
from agentctl.ports import BranchEntry, Item, ItemStore, Snapshot


def settle_branch_reds(o_r: str, snap: Snapshot | None, store: ItemStore) -> list[str]:
    """Close the orphan branch reds (event: why), reopen the ones that found an owner (marked `reopened` in the snapshot
    so route_branch_reds tells that owner), retire the ones gone from the snapshot. Returns the event texts."""
    st = store
    out, live = [], set()
    for e in (snap or {}).get("branches") or []:
        if not e.get("red") or not e.get("alive"):
            continue
        iid = branch_red_id(o_r, e["run"]["databaseId"])
        live.add(iid)
        text = settle_branch_red(st, e, iid, st.item("branch-red", iid))
        if text:
            out.append(text)
    return out + retire_branch_reds(st, o_r, live)


def settle_branch_red(st: ItemStore, e: BranchEntry, iid: str, it: Item | None) -> str | None:
    """One live red branch run: closed when it is an orphan, reopened when it found an owner; the event text, or None."""
    r = e["run"]
    what = f"{e['workflow']} #{r.get('number')} on {e['branch']}"
    refs = {"run": r.get("number"), "workflow": e["workflow"], "branch": e["branch"]}
    if e.get("orphan"):
        if it and it["state"] == "orphaned":
            return None
        it = cast(Item, it or st.put_item("branch-red", iid, "open", {"branch": e["branch"], "workflow": e["workflow"], "run": r}))
        cleanup = "; its finished branch is for `agentctl cleanup`" if e["branch"].startswith("measure/") else ""
        text = f"branch red closed itself: {what}: {e['orphan']}{cleanup}"
        st.transition("branch-red", iid, "orphaned", it["version"], data={"why": e["orphan"]},
                      event={"cause": "ci-verdict", "text": text, "refs": refs})
        return text
    if not (it and it["state"] == "orphaned"):
        return None
    text = f"branch red reopened: {what} → owner {owner_text(e.get('owner'))}"
    st.transition("branch-red", iid, "open", it["version"], data={"why": None}, event={"cause": "ci-verdict", "text": text, "refs": refs})
    unlink_file(routed_path(r["databaseId"]))
    e["reopened"] = True
    return text


def retire_branch_reds(st: ItemStore, o_r: str, live: set[str]) -> list[str]:
    """The repo's open or orphaned branch reds gone from the snapshot (its branch deleted or green) or past their
    deadline: retired, the event texts."""
    out = []
    t = st.clock()
    for it in st.items("branch-red", ["open", "orphaned"]):
        if not it["id"].startswith(f"{o_r}#"):
            continue
        gone = it["id"] not in live
        if gone or it["deadline"] < t:
            d = it["data"]
            text = (f"branch red gone: {d.get('workflow')} #{(d.get('run') or {}).get('number')} on {d.get('branch')}"
                    + (" (its branch deleted or green)" if gone else " (past its deadline)"))
            st.transition("branch-red", it["id"], "gone", it["version"], event={"cause": "ci-verdict", "text": text})
            out.append(text)
    return out


