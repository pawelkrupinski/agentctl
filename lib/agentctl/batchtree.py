# agentctl, part `batchtree`: a batch's tip assembled in a check tree: each entry's commits applied in order, a conflicting one rejected or checked alone, one already on main landed, a duplicate superseded
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git, remote
from agentctl.gitrepo import is_ancestor
from agentctl.waitingdir import ChangeRecords, wlog
from agentctl.conflicts import conflict_cause, conflict_paths
from agentctl.queueslots import queue_verdict
from agentctl.waiting import already_landed
from agentctl.waitingcancel import supersede
from agentctl.waitingmerge import apply_entry
from agentctl.ports import ItemStore


def assemble(st: ItemStore, repo: str, d: str, wt: str, entries: list[dict[str, Any]], base: str, alone: bool = False, autoresolve: bool = False) -> list[dict[str, Any]]:
    """The batch's tip in check tree wt = base + each entry's commits, in order; a conflicting entry is rejected alone
    (alone: a backlog batch's queued change, left out and checked alone -- its own check says whether it applies),
    one already on main LANDED, a duplicate superseded. autoresolve (a backlog batch: its check is the full landing
    check): a source conflict of additions on both sides is resolved (waiting.py A SOURCE CONFLICT IS RESOLVED IN THE
    BATCH); one that is not leaves the member out, held behind the change it conflicts with (`resolve`: strict).
    Returns the kept entries (each with its tip in the batch)."""
    git(wt, "reset", "--hard", "-q", base)
    git(wt, "checkout", "-q", "--force", "--detach", base)
    kept: list[dict[str, Any]] = []
    for e in entries:
        how, x = apply_entry(st, d, wt, e, base, autoresolve=autoresolve)
        if how == "conflict":
            _drop_conflicting(st, d, wt, e, base, x or [], alone, autoresolve)
        elif how == "landed":  # all of it reached main meanwhile: LANDED, and nothing of it is pushed again
            already_landed(st, d, e, x)
        elif how == "duplicate":  # an earlier entry carries the very same change: that one lands it
            _supersede_duplicate(st, d, wt, e, x, kept)
        else:
            e["tip"] = git(wt, "rev-parse", "HEAD").strip()  # its tip IN THE BATCH: bisect and the push read it from disk
            ChangeRecords(st, d).save(e)
            kept.append(e)
    return kept


def _drop_conflicting(st: ItemStore, d: str, wt: str, e: dict[str, Any], base: str, files: list[str], alone: bool, autoresolve: bool) -> None:
    """Entry e does not apply: alone, left out and checked alone (one whose generated files could not be resolved: held
    as before, strict); else rejected."""
    if alone:
        e["batch_alone"] = "regen" if any(" (generated: " in f for f in files) else "resolve" if autoresolve \
            else "conflict"
        ChangeRecords(st, d).save(e)
        wlog(d, f"{e['id']}: does not apply in the backlog batch (conflicts in: {', '.join(files)}): checked alone", st.clock())
        return
    # policy: no-longer-applies
    queue_verdict(st, d, e, "rejected", f"NOT LANDED: main moved while it waited and the change no longer applies "
                                    f"({conflict_cause(wt, e.get('base'), base, files).lstrip('; ')}): rebase onto "
                                    f"{remote()}/main and land again (it keeps its place in the queue)",
                  conflict_files=conflict_paths(files))


def _supersede_duplicate(st: ItemStore, d: str, wt: str, e: dict[str, Any], twin_tip: str | None, kept: list[dict[str, Any]]) -> None:
    """Entry e carries the very same change as an earlier kept entry (the one whose tip is twin_tip's descendant)."""
    owner = next((k for k in kept if twin_tip and is_ancestor(wt, twin_tip, k["tip"])), None)
    supersede(st, d, e, owner["id"] if owner else "an earlier entry",
              "the same change already waits" + (f" as {owner['id']}" if owner else ""))
