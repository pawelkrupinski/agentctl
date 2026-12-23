# agentctl, part `checkhead`: a check round's head: the change rebased onto main in a check tree (or the adopted run's tip), the round over before its checks
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.timefmt import iso_at
from agentctl.core import remote
from agentctl.waitingdir import ChangeRecords
from agentctl.conflicts import conflict_cause, conflict_paths
from agentctl.queueslots import check_tree, queue_verdict
from agentctl.waitingcancel import cancel_entry_remote
from agentctl.waiting import already_landed
from agentctl.treerebase import rebase_in_tree


def round_head(st: Any, d: str, e: dict[str, Any], repo: str, i: int, base: str, rem: dict[str, Any],
               adopt: bool) -> tuple[Any, Any, Any, str, list[Any]]:
    """(check tree, the change's head on it, what it landed as already (via), the base, the rebase's conflicts): the
    adopted run's tip and base, or a new round: the change rebased onto main in a check tree."""
    if adopt:
        return check_tree(repo, i, rem["tip"]), rem["tip"], None, rem["base"], []
    if rem.get("run") is not None and not rem.get("status"):
        cancel_entry_remote(st, e, "superseded by a new round of its checks")
    e.pop("remote", None)
    e.pop("remote_run", None)
    e["round_since"] = iso_at(st.clock())
    ChangeRecords(st, d).save(e)
    tree = check_tree(repo, i, base)
    conflicts: list[Any] = []
    head, via = rebase_in_tree(st, d, tree, e, base, conflicts=conflicts)
    return tree, head, via, base, conflicts


def round_ended(st: Any, d: str, e: dict[str, Any], tree: Any, base: str, head: Any, via: Any,
                conflicts: list[Any]) -> int | None:
    """The round over before its checks: the change landed already (0), or no longer applies on main (rejected, 1);
    None when it applies."""
    if via:
        already_landed(st, d, e, via if via != "an equivalent commit" else None)
        return 0
    if not head:
        # policy: no-longer-applies
        queue_verdict(st, d, e, "rejected", f"NOT LANDED: the change no longer applies on {remote()}/main {base[:10]} "
                      f"(main moved since QUEUED{conflict_cause(tree, e.get('base'), base, conflicts)}): rebase onto "
                      f"{remote()}/main and land again (it keeps its place in the queue)",
                      conflict_files=conflict_paths(conflicts), decided_on=base)
        return 1
    return None
