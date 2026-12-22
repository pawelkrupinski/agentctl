# agentctl, part `repodispatchoff`: the repos whose reds are recorded but never dispatched (the owner's per-repo dispatch off)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
from typing import Any
from agentctl.ports import MetaRows


# DISPATCH OFF PER REPO (the owner, 2026-11-19 ~16:20Z: "no bitcashier builds" -- the laptop CPU-starved). The store's
# meta `repo_dispatch_off` names the repos whose reds are recorded and shown but never offered, dispatched or put to the
# owner (no vault Touch ID ask): red_step holds each in `dispatch-off` (its offer closed, its lease and its owner block
# released), the dispatcher skips any offer of one, and `red auto on --repo R` resumes them (offered at the next tick).
REPO_DISPATCH_OFF = "repo_dispatch_off"


def repo_dispatch_off_all(store: MetaRows) -> dict[str, dict[str, Any]]:
    try:
        v = json.loads(store.meta_get(REPO_DISPATCH_OFF) or "{}")
        return v if isinstance(v, dict) else {}
    except (ValueError, TypeError):
        return {}


def repo_dispatch_off(store: MetaRows, o_r: str) -> dict[str, Any] | None:
    """The record of o_r's dispatch being off (the owner's), or None."""
    return repo_dispatch_off_all(store).get(o_r)


