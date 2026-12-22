# agentctl, part `beats`: the beat files: each loop's last sign of life (the processor's, maintain's, the watchdog's) and its age
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.statefile import note_failure
from agentctl.clock import wall_epoch
from agentctl.paths import state_root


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
