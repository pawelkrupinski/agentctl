# agentctl, part `queuenewest`: re-queueing re-derived: only the newest entry per worktree and branch runs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.queuerecheck import same_change_source
from agentctl.waitingcancel import supersede


def newest_entries(st: Any, d: str, todo: list[Any]) -> list[Any]:
    """The entries of todo that run: of those queued from one worktree and branch the newest, the older superseded."""
    newest: dict[str, Any] = {}
    for e in sorted(todo, key=lambda e: e["seq"]):  # entries queued before re-queueing replaced: the newest one runs
        for k, older in list(newest.items()):
            if same_change_source(older, e["worktree"], e.get("branch") or ""):
                supersede(st, d, older, e["id"], f"{e['worktree']} queued again; only the newest entry runs")
                del newest[k]
        newest[e["id"]] = e
    return [e for e in todo if e["id"] in newest]
