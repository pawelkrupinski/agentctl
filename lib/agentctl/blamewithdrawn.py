# agentctl, part `blamewithdrawn`: a withdrawn blame: whether its revert already landed, the undetermined blame it becomes and where that is written
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
import re
from agentctl.statemachines import machine_state
from agentctl.timefmt import iso_at
from agentctl.core import git, remote
from agentctl.redoffer import red_offer


def landed_revert(repo: Any, rv: dict[str, Any], ch: str) -> str | None:
    """Why the revert of `ch` cannot be withdrawn (it is already on <remote>/main: its red's next run refutes it), or None."""
    if not (rv.get("ok") and repo and os.path.isdir(repo)):
        return None
    git(repo, "fetch", "--quiet", remote(), "main", check=False)
    on_main = git(repo, "log", f"{remote()}/main", "-n", "400", "--format=%H",
                  f"--grep=^Reverts-Change: {re.escape(ch)}$", check=False).stdout.split()
    if on_main:
        return (f"NOT WITHDRAWN: the revert of {ch} is on {remote()}/main ({on_main[0][:10]}): a landed "
                "revert is refuted by its red's next run, which relands it")
    return None


def withdrawn_blame(b: dict[str, Any], ch: str, rv: dict[str, Any], why: str, now: float) -> dict[str, Any]:
    """The blame once withdrawn: undetermined (the normal fixer flow), the dead revert kept under `withdrawn`."""
    w = {"change": ch, "revert": rv, "revived": b.get("revived"), "why": why, "at": iso_at(now)}
    nb = {k: v for k, v in b.items() if k not in ("culprit", "revert", "revived", "parent", "evidence", "reland_due")}
    nb.update(state="undetermined", why=f"withdrawn: {why}", withdrawn=w)
    return nb


def record_withdrawal(store: Any, it: dict[str, Any], nb: dict[str, Any], line: str) -> None:
    """Write the withdrawn blame to the red: its record only when it is already cleared, else offered to a fixer again."""
    cur = store.item("red", it["id"]) or it
    if machine_state("red", cur["state"]).terminal:  # a red already cleared: only its record changes
        store.update_item("red", cur["id"], cur["version"], {"blame": nb})
    else:
        red_offer(store, cur, line, data={"blame": nb}, quiet=True)
