# agentctl, part `fixerlife`: one fixer run: the wrapper of a dispatched fixer, which composes its record, leases, session and outcome
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.hostsleep import keep_awake
from agentctl.redknobs import knob_red_renew
from agentctl.fixerknobs import knob_bg_poll
from agentctl.fixerrecord import FixerRecord
from agentctl.fixerleases import FixerLeases
from agentctl.fixerkeep import LeaseKeeper
from agentctl.fixerlaunch import FixerLaunch
from agentctl.fixersessionrun import FixerSessionRun
from agentctl.fixeroutcome import FixerOutcome
import os
import time
from typing import Any


def red_fixer(a: Any, st: Any) -> int:
    """The dispatched fixer's wrapper (detached): start its background claude session under the red's lease, renew the
    lease by its progress every RED_RENEW_EVERY s, `claude stop` it when the lease is lost (RED-STOP.md), release the
    lease with the verdict from the session's final answer. ONE FIXER LIFECYCLE: its leases are kept as an owner's are
    (heldlease.py)."""
    record = FixerRecord(a.record)
    poll = knob_bg_poll()
    leases = FixerLeases(st, record, poll, os.environ, time.sleep)  # wall: the wrappers wait on and time real processes
    launch = FixerLaunch(record, st, os.environ)
    session = FixerSessionRun(record, leases, LeaseKeeper(leases, knob_red_renew()), launch, poll, time.sleep)  # wall: as above
    keep_awake()  # the laptop must not idle-sleep past the lease's TTL while the fixer holds it (host_slept)
    if not leases.take():
        return 0
    leases.register()
    session.start()
    return FixerOutcome(record, leases).finish(session.verdict)
