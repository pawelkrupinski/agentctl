# agentctl, part `upkeep`: the processor tick's hygiene on every host: the cleanup process, the finished fixers' trees, the test temp dirs, and the disk invariant WD (the laptop's 15-minute pass is maintain.py; log rotation is logrotate.py)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.clock import epoch_now
from agentctl.tickknobs import knob_upkeep_every
from agentctl.govknobs import DISK_MIN_GB, knob_disk_min_gb, knob_disk_path
from agentctl.core import HOME, run_bounded
from agentctl.paths import state_root
from agentctl.conditions import run_probe
from agentctl.upkeeppass import run_upkeep
from agentctl.upkeepinvariants import disk_invariant, probe_disk_free, run_queue_invariant
from agentctl.ports import InboxSink


def maybe_upkeep(store: Any, now_: float | None = None, *, machine: Any, ran_at: dict[str, float], threads: dict[str, Any], inbox: InboxSink) -> list[str]:
    """The tick's upkeep step: at most every UPKEEP_EVERY s, or within 10 min when the disk is low (DISK_MIN_GB); and
    WD, the disk invariant: still low with the last upkeep done, an INVARIANT condition whose probe is that same
    free-space check (it closes itself once space is back; it escalates only while it stays open). ran_at: the
    process's throttles (Caches.ran_at), "upkeep" when the last one started; threads, its bounded threads."""
    t = now_ if now_ is not None else epoch_now()
    min_gb = knob_disk_min_gb()
    pr = run_probe(partial(probe_disk_free, machine=machine), {"path": knob_disk_path() or HOME, "min_gb": min_gb})
    low = pr.ok is False
    out = run_queue_invariant(store, machine, inbox=inbox)
    last = ran_at.get("upkeep", 0.0)
    if t - last >= knob_upkeep_every() or (low and t - last >= 600):
        ran_at["upkeep"] = t

        # in its thread (minutes of git): the tick goes on; it logs to upkeep.log
        done = run_bounded("upkeep", lambda: run_upkeep(store), 1, threads)
        out.append(f"{'done' if done else 'started'}{' (the disk is low: ' + pr.detail + ')' if low else ''} "
                   f"(log {state_root('upkeep.log')})")
        return out
    out += disk_invariant(store, pr, min_gb, low, threads, inbox=inbox)
    return out
