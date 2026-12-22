# agentctl, part `ownerheartbeat`: the owner wrapper's heartbeat lease: its meta, its start, the wrapper still ending
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
import os
from typing import Any
from agentctl.clock import epoch_now
from agentctl.owners import OWNER_MAX, OWNER_TTL, owner_lease
from agentctl.heldlease import HeldLease
from agentctl.statefile import read_record
from agentctl.procs import record_alive, socket_host
from agentctl.leases import lease_meta
from agentctl.owners import owner_record_path
from agentctl.ownerleases import owner_holder
from agentctl.ports import LeaseRows


# ONE START PER FAMILY (2026-11-21 22:12:33Z and 22:12:36Z): the convergence owner, ended ORPHANED, was started twice
# 3 s apart (pids 6921, 7139) -- two of its reds re-offered in two dispatcher passes, each finding no live heartbeat
# because the first wrapper had not taken it yet; the second wrapper ended DUPLICATE. The dispatcher now takes the
# owner's heartbeat lease ITSELF before it starts the wrapper, atomically in the store, and hands it over
# ($AGENTCTL_OWNER_HEARTBEAT): a later pass finds the owner alive and hands it the red; a pass that loses the take is a
# no-op that hands its leases to the owner starting.
OWNER_HEARTBEAT_ENV = "AGENTCTL_OWNER_HEARTBEAT"


def owner_take_heartbeat(st: LeaseRows, fam: str, holder: str, meta: dict[str, Any]) -> dict[str, Any]:
    """The wrapper's heartbeat lease: the one its dispatcher took for it ($AGENTCTL_OWNER_HEARTBEAT, ONE START PER
    FAMILY), still held, its meta made the wrapper's -- else {'lost': why}; with none handed over (`red owner` run by
    hand), taken now -- {'held': ...} when another owner holds it."""
    handed = os.environ.pop(OWNER_HEARTBEAT_ENV, None)
    if not handed:
        return st.acquire(owner_lease(fam), holder, OWNER_TTL, OWNER_MAX, progress=f"beat {int(epoch_now())}",
                          meta=meta)
    x = json.loads(handed)
    hl = HeldLease(owner_lease(fam), x["epoch"], x["secret"], holder, OWNER_TTL)
    gone = hl.renew(st, f"beat {int(epoch_now())}")
    if gone:
        return {"lost": gone[1]}
    st.set_meta(owner_lease(fam), hl.epoch, hl.secret, meta)
    return {"epoch": hl.epoch, "secret": hl.secret}


def owner_meta(fam: str, wt: str | None, pid: int | None, notebook: str | None) -> dict[str, Any]:
    return {"kind": "owner", "family": fam, "worktree": wt, "pid": pid, "notebook": notebook, "host": socket_host()}


def owner_still_ending(store: LeaseRows, fam: str, t: float) -> str | None:
    """Why the family's next owner waits, or None: its last wrapper lost its heartbeat less than OWNER_TTL ago and its
    process still runs (it exits at its next beat; a new one now would race it for the record and the leases)."""
    rec = read_record(owner_record_path(fam)) or {}
    if not rec.get("pid") or rec.get("ended") or not record_alive(rec):
        return None
    gone = float(lease_meta(store.get(owner_lease(fam))).get("released_at") or 0)
    if not gone or t - gone > OWNER_TTL:
        return None
    return f"its owner's last wrapper (pid {rec['pid']}) lost its heartbeat and is ending: the next owner starts after it"


def owner_start_beat(store: LeaseRows, fam: str, wt: str, nb: str | None) -> dict[str, Any]:
    """The heartbeat lease of the family's starting owner, taken for its wrapper (ONE START PER FAMILY): its lease, or
    {'held': ...} when another pass started one a moment ago."""
    return store.acquire(owner_lease(fam), owner_holder(fam), OWNER_TTL, OWNER_MAX, progress=f"beat {int(epoch_now())}",
                         meta=owner_meta(fam, wt, None, nb))


