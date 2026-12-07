# agentctl, part `redrunview`: how a run's reds read on ci-why's rows: the one furthest along, or the run proven fixed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.redrecord import red_active
from agentctl.leases import red_block_of
from agentctl.redask import red_ask
from agentctl.red import red_settled_runs
from agentctl.redunits import red_obs_of_units
from agentctl.redview import red_view


def _settled_view(settled: dict[Any, Any], keys: list[Any], run_key: tuple[Any, Any]) -> dict[str, Any]:
    """A run none of whose reds is active: proven fixed by its callers' runs (never offered again), else observed."""
    done = [settled.get((x, str(run_key[1]))) for x in keys]
    first = done[0] if done else None
    if first is not None and all(done):  # its newest run for good, proven fixed by its callers' runs
        proof = first["data"].get("proof") or "proven fixed by its callers' runs"
        return {"state": "verified", "text": f"verified: {proof}", "short": "verified", "cause": None}
    return {"state": "red", "text": "observed: offered at the next tick", "short": "offering", "cause": None}


RED_STATE_RANK = {"leased": 0, "fix-pending": 1, "blocked-external": 2, "offered": 3, "red": 4}


def _active_view(store: Any, its: list[dict[str, Any]]) -> dict[str, Any]:
    """A run with active reds: the one furthest along reads, the others counted."""
    it = min(its, key=lambda x: RED_STATE_RANK.get(x["state"], 5))
    text, short = red_view(store, it)
    more = f" (+{len(its) - 1} more red{'s' if len(its) > 2 else ''} in this run)" if len(its) > 1 else ""
    blk = red_block_of(it, store) if it["state"] == "blocked-external" else None
    ask = red_ask(it, blk)
    return {"state": it["state"], "text": text + more, "short": short, "cause": it["data"].get("cause"),
            "keys": sorted(x["data"]["key"] for x in its), "until": (blk or {}).get("until"), "ask": ask["q"] if ask else None, "ask_how": ask["how"] if ask else None}


def red_view_of_units(store: Any, units: Any) -> dict[Any, dict[str, Any]]:
    """{(workflow, run id): {state, text, short, cause}} for ci-why's red rows, from the red items their keys name."""
    out, active, settled = {}, red_active(store), None
    groups: dict[Any, list[Any]] = {}
    for key, ob in red_obs_of_units(units).items():
        groups.setdefault((ob["workflow"], ob["run"].get("databaseId")), []).append(key)
    for k, keys in groups.items():
        its = [active[x] for x in keys if x in active]
        if its:
            out[k] = _active_view(store, its)
            continue
        settled = red_settled_runs(store) if settled is None else settled
        out[k] = _settled_view(settled, keys, k)
    return out
