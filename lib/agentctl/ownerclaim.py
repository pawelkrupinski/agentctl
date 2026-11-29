# agentctl, part `ownerclaim`: a family owner's heartbeat lease claimed at launch, or refused with why
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.ownerleases import owner_holder
from agentctl.laptoproleholder import laptop_role_standby
from agentctl.ownerheartbeat import owner_meta, owner_take_heartbeat
import os
from typing import Any


def owner_claim_heartbeat(st: Any, fam: Any, rec: Any) -> Any:
    """The wrapper's heartbeat lease, or None (the refusal printed): a standby machine runs no owner (ONE MACHINE HOLDS
    THE LAPTOP ROLE, server.py), a live owner holds it (DUPLICATE), or the one handed over was lost."""
    standby = laptop_role_standby(st)
    if standby:
        print(f"RED OWNER {fam}: NOT STARTED ({standby})")
        return None
    hb = owner_take_heartbeat(st, fam, owner_holder(fam),
                              owner_meta(fam, rec.get("worktree"), os.getpid(), rec.get("notebook")))
    if "held" in hb:
        print(f"RED OWNER {fam}: DUPLICATE ({hb['held']['holder']} is alive)")
        return None
    if "lost" in hb:
        print(f"RED OWNER {fam}: NOT STARTED: the heartbeat taken for it was lost ({str(hb['lost'])[:300]})")
        return None
    return hb
