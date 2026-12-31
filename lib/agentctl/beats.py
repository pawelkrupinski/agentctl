# agentctl, part `beats`: the beat files: each loop's last sign of life (the processor's, maintain's, the watchdog's) and its age
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.statefile import note_failure
from agentctl.clock import wall_epoch
from agentctl.paths import state_root
from agentctl.watchknobs import knob_w5_max


def beat_path(name: str):
    return state_root(f"{name}.beat")


def write_beat(name: str) -> None:
    try:
        os.makedirs(state_root(), exist_ok=True)
        with open(beat_path(name), "w") as f:
            f.write(f"{wall_epoch():.0f} {os.getpid()}\n")
    except OSError as e:
        note_failure("heartbeat not written", e)


def beat_age(name: str) -> float | None:
    try:
        with open(beat_path(name)) as f:
            return wall_epoch() - float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


BEAT_BOUND_MIN = 5.0
BEAT_BOUND_DIVISOR = 6.0  # a beat is renewed six times inside its reader's staleness limit


def beat_bound(stale_after: float) -> float:
    """How long a written beat may stand before the next write: a sixth of the limit its reader judges silence by
    (W5: 300 s -> 50 s; a write per loop step was ~150 file events a minute that fseventsd logged), at least 5 s."""
    return max(BEAT_BOUND_MIN, stale_after / BEAT_BOUND_DIVISOR)


def beat_due(last_written: float | None, now: float, bound: float) -> bool:
    """Whether the beat is written now: never written, older than `bound`, or the clock went backwards."""
    return last_written is None or now < last_written or now - last_written >= bound


def processor_beat_bound() -> float:
    """The processor beat's write bound: a sixth of W5's limit."""
    return beat_bound(knob_w5_max())
