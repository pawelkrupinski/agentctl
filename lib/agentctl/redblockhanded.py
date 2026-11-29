# agentctl, part `redblockhanded`: the reds' leases `red block`'s caller holds: its own fixer's, handed to the owner with the block; a live fixer of another refuses
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statefile import read_record
from agentctl.fixerrecords import own_fixer_record_path
from agentctl.redrecord import lease_is_live, red_lease
from agentctl.leases import lease_meta
from agentctl.ownerleases import owner_holder
from agentctl.redblocktarget import NotBlocked


def is_handed_lease(st: Any, name: str, own: Any) -> bool:
    """True when the live red lease `name` is the block caller's own, or its family owner's (A FAMILY OWNER blocks a red
    it holds: issues 20261106T210149-680984, 20261119T015532-983695: "a live fixer is on #1005:
    laptop:owner:convergence" -- the owner itself)."""
    row = st.get(name)
    fam = own.get("family")
    if not lease_is_live(row, st.clock()):
        return False
    return (name == own.get("lease") and row["epoch"] == own.get("epoch")) \
        or bool(fam and row["holder"] == owner_holder(fam) and lease_meta(row).get("family") == fam)


def handed_leases(st: Any, items: list[Any]) -> list[str]:
    """The reds' leases the block's caller holds (its own fixer's, handed to the owner with the block)."""
    own = read_record(own_fixer_record_path() or "") or {}
    return [x for x in (red_lease(it["data"]["key"]) for it in items) if is_handed_lease(st, x, own)]


def refuse_live_fixer(st: Any, items: list[Any], handed: list[str], n: str) -> None:
    """Raises NotBlocked when a fixer other than the caller holds one of the reds."""
    for it in items:
        name = red_lease(it["data"]["key"])
        if name not in handed and lease_is_live(st.get(name), st.clock()):
            raise NotBlocked(1, f"a live fixer is on #{n}: {st.get(name)['holder']}")
