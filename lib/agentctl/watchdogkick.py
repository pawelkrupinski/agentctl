# agentctl, part `watchdogkick`: `agentctl watchdog`'s kick of a silent processor: the awake clock, the kick that keeps its store token
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import time
from typing import Any
from agentctl.statefile import write_json
from agentctl.clock import wall_epoch
from agentctl.watchknobs import knob_kick_handoff_wait, knob_w5_max, knob_watchdog_sleep_gap
from agentctl.core import attempt, pid_alive
from agentctl.launchd import SERVICE_LABEL, launchctl
from agentctl.agewords import fmt_age
from agentctl.paths import state_root
from agentctl.beats import beat_age, beat_path
from agentctl.tokensocket import TOKEN_SHAPE, hand_token, processor_sock, token_request
from agentctl.invariantw2 import watchdog_state


WATCHDOG_KICK_GAP = 600


def awake_since(st: dict[str, Any], now: float, gap: float | None) -> float:
    """When the laptop last woke, as the watchdog saw it: a pass whose own previous pass is `gap` old, past
    WATCHDOG_SLEEP_GAP, slept through it (launchd runs no job while the laptop sleeps) and starts the clock again at
    `now`. 0 when the watchdog has never seen a gap (no evidence of sleep). gap: the watchdog beat's age read before
    this pass's write_beat (None: never beaten)."""
    if gap is not None and gap > knob_watchdog_sleep_gap():
        return now
    return float(st.get("awake_since") or 0)


def kick_processor() -> str:
    """Kickstart the processor WITHOUT losing its store token (2026-11-15 16:58: a W5 kick left the new process
    tokenless, nothing landed for 1 h 38 min until the owner handed it over). The old processor is asked for the token
    on its socket first -- served on a thread of its own, it answers even when its loop is stuck -- then, once the old
    pid is gone, the token goes to the process launchd starts, over the same 0600 socket. In this process's memory
    only, never on disk. A processor that does not answer holds nothing to keep: the plain kick, as before."""
    path = processor_sock()
    held = attempt(lambda: token_request(path) if os.path.exists(path) else "", "", catch=(OSError,))
    old_pid = attempt(lambda: int(open(beat_path("processor")).read().split()[1]), None,
                      catch=(OSError, ValueError, IndexError))
    launchctl("kickstart", "-k", f"gui/{os.getuid()}/{SERVICE_LABEL}")
    if not TOKEN_SHAPE.fullmatch(held):
        return "it held no token"
    end = wall_epoch() + knob_kick_handoff_wait()
    while wall_epoch() < end:
        if not (old_pid and old_pid != os.getpid() and pid_alive(old_pid)):
            if hand_token(path, held) is not None:
                return "its token handed to the new processor"
        time.sleep(0.5)  # wall: waits on and times real processes and threads
    return f"the new processor did not listen within {fmt_age(knob_kick_handoff_wait())}: its token is lost"


def kick_silent_processor(st: Any, woke: Any, clock: Any) -> Any:
    """Only for a processor silent past 3 x W5_MAX of AWAKE time (a beat the laptop slept through is no silence:
    2026-11-15 16:58, a dark wake), at most every WATCHDOG_KICK_GAP; the kick keeps its token."""
    silent = min(beat_age("processor") or 0, clock.time() - woke)
    if silent > 3 * knob_w5_max() and clock.time() - float(st.get("kicked_at") or 0) >= WATCHDOG_KICK_GAP:
        st["kicked_at"] = clock.time()
        write_json(state_root("watchdog.json"), {**watchdog_state(), "kicked_at": st["kicked_at"]})
        print(f"W5: kickstarted {SERVICE_LABEL} ({kick_processor()})")
