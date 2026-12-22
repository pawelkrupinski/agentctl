# agentctl, part `landbeat`: a land run's lease heartbeat: the beat it renews at every poll and the loss it ends the run on
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.leasetable import LeaseLost
from agentctl.core import print_error
from agentctl.store import StoreUnavailable
from agentctl.ports import LeaseSet


def beat_mark(step: str, size: int, cpu: float | None, polls: int = 0, quiet_ok: bool = False) -> str:
    """The progress mark a poll renews the leases with: output bytes and whole CPU seconds -- and, for a quiet_ok step,
    the poll count (every poll is progress: its own stall bound judges it)."""
    return f"{step}:{size}:{int(cpu or 0)}" + (f":{polls}" if quiet_ok else "")


def watch_lease_loss(step: Any, size: Any, cpu: Any, polls: Any, quiet_ok: Any, *, leases: LeaseSet) -> Any:
    """Why the landing lease was lost at this poll (it renews on real progress only: output bytes, whole CPU seconds),
    else None. A store that did not answer is no verdict: renewed at the next poll (a lease lapsed meanwhile is lost)."""
    try:
        leases.beat(beat_mark(step, size, cpu, polls, quiet_ok))
    except LeaseLost as ex:
        return f"{ex} (no progress within its TTL)"
    except StoreUnavailable as ex:
        print_error(f"{step}: the store did not answer the lease renewal ({str(ex)[:120]})")
    return None
