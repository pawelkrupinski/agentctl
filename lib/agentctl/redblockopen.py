# agentctl, part `redblockopen`: the block lease `red block` opens or joins: its plan, its meta (the probe, the owner's command and question) and what is told
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from dataclasses import dataclass
from typing import Any
from agentctl.clock import epoch_now
from agentctl.redrecord import lease_is_live, red_what
from agentctl.leases import block_lease, lease_meta
from agentctl.redask import OWNER_CAUSES, OWNER_CAUSE_CATEGORY
from agentctl.redblock import BLOCK_MAX, BLOCK_TTL
from agentctl.redblocktarget import NotBlocked


def join_block(st: Any, lname: str, row: Any, keys: list[Any]) -> None:
    """The reds' keys added to a live block lease's."""
    st.set_meta(lname, row["epoch"], row["secret"], {"keys": sorted(set(lease_meta(row).get("keys") or []) | set(keys))})


@dataclass(frozen=True)
class BlockPlan:
    """What `red block` decided: the reds it blocks, the probe that clears it, and the lease it joins or opens."""
    lname: Any
    owner_cause: Any
    items: Any
    iprobe: Any
    words: str
    details: str
    workflow: Any

    @property
    def keys(self) -> list[Any]:
        return [it["data"]["key"] for it in self.items]

    @property
    def what(self) -> str:
        return ", ".join(red_what(it["data"]) for it in self.items)


def block_meta(a: Any, plan: BlockPlan) -> dict[str, Any]:
    """The meta of a new block lease: its probe, the owner's command and question, the reds it holds."""
    cause, ip, oc = getattr(a, "cause", None), plan.iprobe, plan.owner_cause
    text = f"BLOCKED: {cause} down (auto-clears when {plan.words})" if cause else f"BLOCKED ON OWNER: {plan.details}"
    return {"kind": "block", "owner_cause": oc, "cmd": a.owner_cmd,
            "cause": cause, "question": f"run `! {a.owner_cmd}` ({OWNER_CAUSES[oc]})" +
                                        (f" -- {a.note}" if getattr(a, "note", "") else ""),
            "probe": {"kind": ip.kind, "args": ip.args}, "until": plan.words, "keys": plan.keys, "text": text,
            "details": plan.details, "verify": not (ip.kind == "workflow_green" and ip.args.get("workflow") == plan.workflow),
            "probed_at": epoch_now()}


def open_block(st: Any, a: Any, plan: BlockPlan) -> str:
    """Acquires the block lease (named after the cause, else the first red) and tells what it holds: the lease's name.
    NotBlocked when another holder has the name."""
    cause, ip, oc = getattr(a, "cause", None), plan.iprobe, plan.owner_cause
    lname = plan.lname or block_lease(plan.keys[0])
    r = st.acquire(lname, f"owner:{oc}", BLOCK_TTL, BLOCK_MAX, progress=f"{ip.detail}@{int(epoch_now())}",
                   meta={**block_meta(a, plan), "category": OWNER_CAUSE_CATEGORY[oc]})
    same = st.get(lname) if "held" in r else None
    if "held" in r and lease_meta(same).get("kind") != "block":
        raise NotBlocked(1, f"{lname} is held by {r['held']['holder']}")
    if same:  # the run's block is already up (named after its first red): these reds join it
        join_block(st, lname, same, plan.keys)
        print(f"already blocked: {plan.what} joined {lname}: {lease_meta(same).get('text')}")
    else:  # the owner is told by the tick (red_owner_reminders: ONE inbox entry and a notification, then reminders)
        head = f"{cause} down (blocks {plan.what})" if cause else plan.what
        print(f"RED BLOCKED ON OWNER [{OWNER_CAUSE_CATEGORY[oc]}]: {head}: {plan.details} "
              f"({ip.detail}; `agentctl red status`)")
    return lname


def existing_block(st: Any, cause: Any) -> tuple[Any, Any, Any]:
    """(lease name, its live row or None, its meta) of the outage lease --cause names."""
    lname = block_lease(cause=cause) if cause else None
    old = st.get(lname) if lname else None
    old = old if lease_is_live(old, st.clock()) else None
    return lname, old, lease_meta(old)
