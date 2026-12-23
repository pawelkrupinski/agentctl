# agentctl, part `orphanfixer`: a background fixer in an orphan's worktree, told its last verdict
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Optional
from agentctl.timefmt import iso_at
import glob
from agentctl.repos import slug
from agentctl.paths import recovery_dir, reds_dir, tilde
from agentctl.fixerrecords import fixer_records
from agentctl.fixerenv import fixer_env
from agentctl.fixerspawn import spawn_fixer


def orphan_fixers_path() -> str:
    path: str = recovery_dir("orphan-fixers.json")
    return path


def orphan_fixers_alive() -> list[dict[str, Any]]:
    return _orphans_alive(fixer_records())


def _orphans_alive(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in records if r.get("orphan") and r.get("alive")]


def orphan_dispatch(repo: str, wt: str, name: str, verdict: Optional[str], now: float) -> tuple[bool, str]:
    """A background fixer IN the orphan's worktree (its author's), told the last verdict. (ok, message)."""
    num = f"orphan-{name}"
    d = reds_dir(num)
    os.makedirs(d, exist_ok=True)
    k = 1 + len(glob.glob(os.path.join(glob.escape(d), "fixer*.json")))
    rec_path = os.path.join(d, "fixer.json" if k == 1 else f"fixer-{k}.json")
    rec: dict[str, Any] = {"sig": None, "sigs": [], "jobs": ["land"], "run": num, "run_id": None, "workflow": "Unlanded change",
           "job": "land", "kind": "test", "line": (verdict or "")[:400], "gate": False, "worktree": wt, "started": iso_at(now),
           "why": "orphaned change, author gone, its checks rejected it", "log": os.path.join(d, f"claude-{k}.log"),
           "names": [num], "orphan": True}
    p = spawn_fixer(repo, d, rec_path, rec, wt, fixer_env(slug(repo), num))
    return True, f"fixer pid {p.pid} in {tilde(wt)}"
