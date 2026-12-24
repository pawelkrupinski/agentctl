# agentctl, part `ownerleases`: a family owner's leases: the families each holder owns, handed to it and dropped, told to its session, listed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Iterable
from agentctl.ports import LeaseRows
from agentctl.filelock import FileLock
import os
from agentctl.statefile import read_record, write_json
from agentctl.redrepos import red_families
from agentctl.redrecord import lease_is_live
from agentctl.owners import owner_dir, owner_lease, owner_record_path


def owner_holder(fam: str):
    return f"laptop:owner:{fam}"


def owner_leases_path(fam: str):
    return os.path.join(owner_dir(fam), "leases.json")


def family_owned(fam: str):
    """A configured family with a long-lived owner (red-families.json `"owner": true`)."""
    return _has_owner(fam, red_families())


def _has_owner(fam: str, families: list[dict[str, Any]]) -> bool:
    return any(f["name"] == fam and f.get("owner") for f in families)


def owner_leases(fam: str):
    return read_record(owner_leases_path(fam), {})


def owner_set_leases(fam: str, leases: dict[str, dict[str, Any]]):
    write_json(owner_leases_path(fam), leases, indent=None, mode=0o600)  # lease secrets: the owner's eyes only


def owner_change_leases(fam: str, change: Callable[[dict[str, dict[str, Any]]], None]):
    """The family's leases read, changed in place by change(leases) and written back, under the family's lock."""
    with FileLock(os.path.join(owner_dir(fam), ".lock")):
        leases = owner_leases(fam)
        change(leases)
        owner_set_leases(fam, leases)


def owner_hand(fam: str, name: str, took: dict[str, Any], now: float):
    """The dispatcher hands a red lease it took for the owner to the owner's wrapper (its inbox of leases)."""
    owner_change_leases(fam, lambda leases: leases.update(
        {name: {"epoch": took["epoch"], "secret": took["secret"], "at": now}}))


def owner_drop(fam: str, names: Iterable[str]):
    def drop(leases: dict[str, dict[str, Any]]):
        for n in names:
            leases.pop(n, None)
    owner_change_leases(fam, drop)


def owner_tell_leases(st: LeaseRows, leases: dict[str, dict[str, Any]], told: dict[str, tuple[Any, Any, str]], bid: str, wt: str, me: int, rec: dict[str, Any]):
    """Each red lease the owner holds carries its worktree, notebook, wrapper pid and session (`red status` shows the
    holder's worktree, never "?"): sent once per lease epoch and session."""
    for n, x in leases.items():
        key = (x.get("epoch"), rec.get("session"), bid)
        if told.get(n) == key:
            continue
        st.set_meta(n, x["epoch"], x["secret"], {"worktree": wt, "notebook": rec.get("notebook"), "pid": me,
                                                  "session": rec.get("session"), "bg_id": bid})
        told[n] = key


def owners_status(store: LeaseRows, t: float) -> list[dict[str, Any]]:
    """Each configured owner family: its record and whether its heartbeat lives (the status model's `owners`)."""
    out = []
    for f in red_families():
        if not f.get("owner"):
            continue
        rec = read_record(owner_record_path(f["name"])) or {}
        row = store.get(owner_lease(f["name"]))
        out.append({"family": f["name"], "alive": lease_is_live(row, t), "worktree": rec.get("worktree"),
                    "notebook": rec.get("notebook"), "session": rec.get("session"), "turn": rec.get("turn"),
                    "restarts": rec.get("restarts"), "started": rec.get("started"), "ended": rec.get("ended"),
                    "verdict": rec.get("verdict"), "reds": len(owner_leases(f["name"])),
                    "context": rec.get("context_tokens"), "rollovers": rec.get("rollovers") or []})
    return out
