# agentctl, part `batchitem`: the batch item: made, the one `land status` shows, its members read, a failure retried or rejected
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
import os
from agentctl.statemachines import machine_state
from agentctl.queueknobs import knob_batch_retry_max
from agentctl.core import remote
from agentctl.repos import repo_of_waiting
from agentctl.waitingdir import ChangeRecords, entry_final, wlog
from agentctl.conditions import open_condition, run_probe
from agentctl.conditions import probe_git_fetch
from agentctl.ports import InboxSink, Item, ItemStore
from agentctl.batchrecord import attempt_ended, record_attempts


def status_batch(st: ItemStore, d: str) -> Item | None:
    """The batch `land status` shows: this host's, else (the laptop) the one ci-runner's reconciler runs."""
    return current_batch(st, d) or current_batch(st, d, any_key=True)


def new_batch(st: ItemStore, d: str, state: str, depth: str | None = None) -> Item:
    key = batch_key(d)
    n = st.next_seq(f"batch_seq:{key}")
    item = st.put_item("batch", f"{key}#{n}", state, {"retries": 0, **({"depth": depth} if depth else {})})
    assert item is not None, f"the batch {key}#{n} was just created"  # the store answers the row it wrote
    return item


def batch_fail(st: ItemStore, d: str, it: Item, why: str, n_changes: int = 0, *, inbox: InboxSink) -> Item:
    """A batch that did not land: assembled again, or after BATCH_RETRY_MAX tries held (with a condition on the git
    route, cleared by git answering)."""
    n = int(it["data"].get("retries") or 0) + 1
    limit = knob_batch_retry_max()
    if record_attempts(st, it["id"], lambda a: attempt_ended(a, "failed", st.clock(), why=why)):
        it = st.item("batch", it["id"]) or it  # recording bumps the item's version
    if n < limit:
        wlog(d, f"the batch {it['id']} did not land ({why}): retry {n}/{limit}")
        return batch_move(st, it, "assembling", {"retries": n}, text=f"batch {it['id']}: did not land ({why}): retry {n}/{limit}")
    text = (f"HELD: the batch {it['id']} ({n_changes} change(s)) did not land {n} times ({why}); it is assembled again "
            f"when git can read {remote()}/main, or in 30 min")
    wlog(d, text)
    it = batch_move(st, it, "held", {"retries": 0, "why": why}, text=text, severity="escalate")
    open_condition("STALLED", text, run_probe(probe_git_fetch, {"repo": repo_of_waiting(d)}),
                   [("clear_hold", {"d": d})], key=f"batch-retry-{it['id'].replace('#', '-')}", command="waiting",
                   store=st, inbox=inbox)
    return it


def batch_members(st: ItemStore, d: str, it: Item) -> list[dict[str, Any]]:
    """The batch's open member entries, in batch order: waiting entries (a red batch's) or a backlog batch's queued ones."""
    ids = it["data"].get("members") or []
    every = {e["id"]: e for e in ChangeRecords(st, d).every()}
    es = {i: e for i, e in every.items() if not entry_final(e.get("status"))}
    gone = [i for i in ids if i not in every]  # a final entry left the batch for a reason; one with no record is odd
    if gone:
        wlog(d, f"the batch {it['id']}: member(s) {', '.join(gone)} have no entry: left out")
    return [es[i] for i in ids if i in es]


def batch_key(d: str) -> str:
    return os.path.basename(d.rstrip("/"))


def current_batch(st: ItemStore, d: str, any_key: bool = False) -> Item | None:
    """The repository's open batch item, or None. any_key: whichever host's key it carries -- the laptop's `land
    status` reads ci-runner's store, whose batch is keyed by ci-runner's waiting dir (var_lib_agentctl_movies_.git),
    never the laptop's (2026-10-30: batch #4 checked for an hour while `land status` showed no batch at all)."""
    key = batch_key(d)
    open_ = [it for it in st.items("batch") if (any_key or it["id"].startswith(key + "#"))
             and not machine_state("batch", it["state"]).terminal]
    return max(open_, key=lambda it: int(it["id"].rsplit("#", 1)[1])) if open_ else None


def batch_move(st: ItemStore, it: Item, to: str, data: dict[str, Any] | None = None, text: str | None = None, severity: str | None = None, cause: str = "batch") -> Item:
    """Batch item `it` moved to `to`; cause: why (the batch's own step unless said: a red gate, a deadline)."""
    ev = {"text": text or f"batch {it['id']}: {it['state']} -> {to}", "cause": cause}
    if severity:
        ev["severity"] = severity
    st.transition("batch", it["id"], to, it["version"], data=data, event=ev)
    return batch_row(st, it["id"])


def batch_row(st: ItemStore, bid: str) -> Item:
    """The batch item `bid` as the store holds it now (a batch item is never deleted, so a missing row is a bug)."""
    row = st.item("batch", bid)
    assert row is not None, f"the batch {bid} has no row"
    return row
