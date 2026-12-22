# agentctl, part `strandedchanges`: the stranded changes: an open store change its queue has no entry for, a condition naming it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.answer import Answer
from agentctl.statemachines import machine_state, open_items
from agentctl.repos import movies_repo_path
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.conditions import open_condition, run_probe
from agentctl.ports import InboxSink, ItemStore


def stranded_changes(repo: str, d: str, store: ItemStore, now_: float | None = None, *, inbox: InboxSink) -> list[str]:
    """THE SERVER'S: each open store change item its queue (d) has no entry for -- no source, nothing will ever check,
    push or close it -- opens a STRANDED CHANGE condition naming it; its probe (the item closed, or an entry for it)
    closes it. Returns the ids."""
    st = store
    entries = {e["id"] for e in ChangeRecords(st, d).every()}
    out: list[str] = []
    for it in open_items(st, "change"):
        if it["id"] in entries:
            continue
        r = run_probe(partial(probe_change_source, store=st), {"id": it["id"], "repo": repo})
        if r.ok is Answer.NO:
            dd = it.get("data") or {}
            open_condition("change-stranded", f"STRANDED CHANGE {it['id']} ({it['state']}, head "
                           f"{str(dd.get('head') or '?')[:10]}, {dd.get('worktree') or '?'}): no queue entry carries it, "
                           "so nothing checks, pushes or closes it. Landed: it closes itself once a clone with its "
                           f"commits sees them on main. Else `agentctl land cancel {it['id']}`, and land it again.",
                           r, [], key=f"change-stranded-{it['id']}", store=st, inbox=inbox)
            out.append(it["id"])
    return out


def probe_change_source(a: dict[str, Any], store: ItemStore) -> tuple[bool, str]:
    """The change item is closed, or the server's queue carries it again."""
    it = store.item("change", a["id"])
    if not it or machine_state("change", it["state"]).terminal:
        return True, f"change {a['id']} is {it['state'] if it else 'gone'}"
    d = waiting_state(a.get("repo") or movies_repo_path())[0]
    if ChangeRecords(store, d).get(a["id"]):
        return True, f"change {a['id']} is in the queue"
    return False, f"change {a['id']} is {it['state']} and no queue entry carries it"
