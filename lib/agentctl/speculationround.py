# agentctl, part `speculationround`: THE EXECUTOR of a held change's speculative verification: the change on the batch's tip in a free check tree, verified, its verdict recorded on its item (never its state)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import copy
import os
from typing import Any
from agentctl.waitingdir import ChangeRecords, waiting_state
from agentctl.queue import VERIFY_MODE
from agentctl.queueslots import check_tree
from agentctl.treerebase import rebase_in_tree
from agentctl.checkmode import verify_mode_or_full
from agentctl.entrychecks import run_entry_checks
from agentctl.checkround import entry_executor, in_check_tree
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, TimeSource
from agentctl.speculation import SPECULATION_KEY, speculation_of

SPECULATIVE_SUFFIX = "-speculative"  # the round's own name: its check branch, log and records never the change's


def speculate_entry(repo: str, eid: str, clock: TimeSource, store: Any, *, machine: MachineProbe, inbox: InboxSink) -> int:
    """`waiting speculate <id>` (detached; the tick starts it, speculationtick.py): holding the change's check lease
    (no other executor of it meanwhile) and a free check tree, its commits on the batch's tip are verified, and the
    verdict -- passed, failed, void -- merged into its item's speculation record. The change's state and record are
    never written: a speculation decides nothing until the batch lands exactly as speculated (queuerebase.py)."""
    d, _c, _w = waiting_state(repo)
    with entry_executor(store, eid, "speculate") as own:
        spec = speculation_of(store.item("change", eid)) if own else None
        e = ChangeRecords(store, d).get(eid) if spec else None
        if spec is None or not e or e.get("status") != "checked" or spec.get("state") != "running":  # the tick reaps it
            return 0
        ended = in_check_tree(store, repo, d, False, lambda i, _holding: speculative_round(
            store, repo, d, e, spec["base"], i, clock, own, machine=machine, inbox=inbox))
        record_speculation(store, eid, spec, ended or {"state": "void", "why": "every check tree was busy"})
    return 0


def record_speculation(store: Any, eid: str, spec: dict[str, Any], ended: dict[str, Any]) -> None:
    """The round's verdict merged into the change's speculation record -- when that record is still this round's (the
    tick may have reaped it meanwhile: a newer one is never overwritten by an older round)."""
    cur = speculation_of(store.item("change", eid)) or {}
    if cur.get("started") == spec.get("started") and cur.get("base") == spec.get("base"):
        store.merge_item("change", eid, {SPECULATION_KEY: {**spec, **ended}})


def speculative_copy(e: dict[str, Any]) -> dict[str, Any]:
    """The change as the speculative round handles it: a copy under its own id, with no state, sequence or remote
    record, so nothing the round's steps save or mirror is ever the change's own record (ChangeRecords saves no
    state-less entry; save_remote none without a sequence)."""
    shadow = copy.deepcopy(e)
    shadow.update(id=f"{e['id']}{SPECULATIVE_SUFFIX}", status=None, seq=None)
    shadow.pop("remote", None)
    shadow.pop("remote_run", None)
    return shadow


def speculative_round(store: Any, repo: str, d: str, e: dict[str, Any], base: str, i: int, clock: TimeSource, own: Any, *,
                      machine: MachineProbe, inbox: InboxSink) -> dict[str, Any]:
    """Change e's commits on base (the batch's tip) in check tree i, verified as its verify round on that main would be:
    `void` when they do not apply exactly as they are, or the tip asks a full check (no verification), else `passed` /
    `failed` with the tip it verified."""
    shadow = speculative_copy(e)
    tree = check_tree(repo, i, base)
    head, _via = rebase_in_tree(store, d, tree, shadow, base, regen=False, conflicts=[])
    if not head or shadow.get("commits") != e.get("commits"):
        return {"state": "void", "why": "its commits do not apply as they are on the batch's tip"}
    if verify_mode_or_full(d, shadow, tree, base, head) != VERIFY_MODE:
        return {"state": "void", "why": "the batch's tip asks a full check of it, not a verification"}
    ok, _out, where = run_entry_checks(repo, d, shadow, tree, base, head, VERIFY_MODE, "check",
                                       os.path.join(d, f"check-{shadow['id']}"), clock, store, own, machine=machine,
                                       inbox=inbox)
    return {"state": "passed" if ok else "failed", "tip": head, "tree": i, "areas": shadow.get("verify_areas"),
            "where": where}
