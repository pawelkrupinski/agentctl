# agentctl, part `branchreds`: the snapshot's live branch reds, the record of one routed, and whether one predicts main red
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.paths import dispatches_dir
from agentctl.statefile import read_record


def routed_path(rid: int) -> str:
    return dispatches_dir("routed", f"{rid}.json")


def branch_reds(snap: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The snapshot's live branch reds: failed, branch still there (newest run of that workflow on it), not an orphan
    (an orphan closed itself: settle_branch_reds)."""
    return [e for e in (snap or {}).get("branches") or [] if e.get("red") and e.get("alive") and not e.get("orphan")]


def entry_predicts(e: dict[str, Any]) -> bool:
    """PREDICTS MAIN RED, unless the routed failure is infra-shaped only (a runner's trouble predicts nothing)."""
    return bool(e.get("predicts")) and not (read_record(routed_path(e["run"]["databaseId"])) or {}).get("infra")
