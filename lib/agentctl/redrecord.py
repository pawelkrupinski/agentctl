# agentctl, part `redrecord`: a red's record: its lease's name and liveness, the names it answers to and what it is, its keys
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
from typing import Any, overload
from agentctl.statemachines import machine_state, open_items
from agentctl.repos import RED_PRIMARY, red_job_names, red_repo_of, red_repo_short
from agentctl.ports import Item, ItemStore
from agentctl.itemfind import find_items
from agentctl.workflows import LOCAL_FLOW
from agentctl.classify import norm_line
from agentctl.redrepos import red_is_other, red_repo_key


def snap_latest(snap: dict[str, Any] | None, workflow: Any) -> dict[str, Any]:
    """The newest decided run on main of `workflow` in a CI snapshot (ci_state_load's), or {} when it holds none."""
    return ((snap or {}).get("latest") or {}).get(workflow) or {}


def lacked_data(d: dict[str, Any]) -> bool:
    """The red's newest run was read as lacking data (red_missing_data kept the verdict on the red, per run)."""
    return bool(d.get("missing_data") and d.get("missing_data_run") == (d.get("last_run") or {}).get("databaseId"))


def red_lease(key: str) -> str:
    return f"red/{key}"


def lease_is_live(row: dict[str, Any] | None, t: float) -> bool:
    """THE LEASE LIVENESS: a holder, and an expiry after t (the caller's clock: the store's, or the tick's)."""
    return bool(row and row.get("holder") and row["expires_at"] > t)


def red_names(d: dict[str, Any]) -> set[Any]:
    return set(d.get("runs") or []) | {d.get("key")} | ({"local"} if d.get("workflow") == LOCAL_FLOW else set())


def red_what(d: dict[str, Any]) -> str:
    jobs = red_job_names(d)
    o_r = red_repo_of(d)
    return ("" if o_r == RED_PRIMARY else f"{red_repo_short(o_r)} ") + f"{d.get('workflow')} #{(d.get('last_run') or {}).get('number')}" + (f" [{', '.join(jobs)}]" if jobs else "")


def red_active(store: Any) -> dict[str, dict[str, Any]]:
    """{key: item} of the non-terminal reds (one per key)."""
    out = {}
    for it in open_items(store, "red"):
        out[it["data"].get("key") or it["id"]] = it
    return out


RED_RECURRING = 3            # landed fixes the same failure outlived: `recurring`, and its fixer hunts the root cause


def red_of_key(store: Any, key: str) -> Any:
    """The red item of key now: its open spell, else its newest closed one. A store that does not answer raises
    (review 2026-11-26: it read as "no such red", and a wait on that red was ended as if the red were gone)."""
    for it in open_items(store, "red"):
        if it["data"].get("key") == key:
            return it
    return red_closed_of(store, key)


def red_closed_of(store: Any, key: str) -> Any:
    """The newest closed (terminal) red item of a red key or id -- `key`, `key.2`, ... -- or None. The spells are read
    from ONE listing, the store keeping the reds whose id holds the key (never one store read each, review 2026-11-26,
    B 19, nor every red: 2026-12-23, 5.1 MB)."""
    base = re.sub(r"\.\d+$", "", key)
    spells = {it["id"]: it for it in find_items(store, "red", id_part=base)}
    last, n = None, 1
    while n < 200:
        it = spells.get(base if n == 1 else f"{base}.{n}")
        if it is None:
            break
        last, n = it, n + 1
    if last is None or not machine_state("red", last["state"]).terminal:
        return None
    return last


@overload
def canon_job(job: str) -> str: ...
@overload
def canon_job(job: None) -> None: ...
def canon_job(job: str | None) -> str | None:
    """A job's name as red keys have always spelled it: ci.yml's page tests were `page tests (<engine> / <variant>)` until
    2026-11-01 and are now `page-tests-<engine> (<variant>)`; the new name keys as the old, so an open red keeps its key."""
    import re
    m = re.fullmatch(r"((?:\S+ / )*)page-tests-(safari|chrome) \((.+)\)", job or "")
    return f"{m.group(1)}page tests ({m.group(2)} / {m.group(3)})" if m else job


def red_key(workflow: str, job: str | None, line: str | None) -> str:
    """A red's identity: its workflow and normalized first error line (the failing test or step); the job only when no
    line was read. Never the job name alone: matrix jobs failing the same way are one red."""
    import hashlib
    n = norm_line(line)
    return hashlib.sha1((f"{workflow}\0{n}" if n else f"{workflow}\0job {canon_job(job)}").encode()).hexdigest()[:12]


def red_active_of(store: ItemStore, o_r: str) -> dict[str, dict[str, Any]]:
    """red_active, only o_r's reds: another watched repo's own, else the primary's (a red with no `repo`)."""
    return _of_repo(red_active(store), o_r if red_is_other(o_r) else RED_PRIMARY)


def _of_repo(active: dict[str, dict[str, Any]], repo: str) -> dict[str, dict[str, Any]]:
    return {k: it for k, it in active.items() if red_repo_of(it["data"]) == repo}


def red_stored(store: ItemStore, red_id: str) -> Item:
    """The red as the store holds it now: one this process just read or wrote is still there."""
    stored = store.item("red", red_id)
    assert stored is not None, f"the red {red_id} is still there"
    return stored


def red_obs_for(o_r: str, obs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Observations keyed for the store: another repo's keys bound to it (red_repo_key), the primary's as they are."""
    if not red_is_other(o_r):
        return obs
    out: dict[str, dict[str, Any]] = {}
    for key, ob in obs.items():
        k = red_repo_key(o_r, key)
        out[k] = dict(ob, key=k)
    return out


def red_item_of_run(store: ItemStore, n: object, workflow: str | None = None) -> list[dict[str, Any]]:
    """The non-terminal reds a run number or id names (newest spell first)."""
    n = str(n).lstrip("#")
    return [it for it in red_active(store).values() if n in set(it["data"].get("runs") or [])
            and (workflow is None or it["data"].get("workflow") == workflow)]


