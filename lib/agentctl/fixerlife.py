# agentctl, part `fixerlife`: one fixer run: the wrapper of a dispatched fixer, which composes its record, leases, session and outcome
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.hostsleep import keep_awake
from agentctl.fixerrecord import FixerRecord
from agentctl.fixerleases import FixerLeases
from agentctl.fixerkeep import LeaseKeeper
from agentctl.fixerlaunch import FixerLaunch
from agentctl.fixersessionrun import FixerSessionRun
from agentctl.fixeroutcome import FixerOutcome
from agentctl.ports import InboxSink
import os
from typing import Any
from agentctl.clock import wall_sleep


def red_fixer(a: Any, st: Any, *, inbox: InboxSink) -> int:
    """The dispatched fixer's wrapper (detached): start its background claude session under the red's lease, renew the
    lease by its progress every RED_RENEW_EVERY s, `claude stop` it when the lease is lost (RED-STOP.md), release the
    lease with the verdict from the session's final answer. ONE FIXER LIFECYCLE: its leases are kept as an owner's are
    (heldlease.py)."""
    record = FixerRecord(a.record)
    leases = FixerLeases(st, record, os.environ, wall_sleep, st.clock)  # wall: the wrappers wait on and time real processes
    launch = FixerLaunch(record, st, os.environ)
    session = FixerSessionRun(record, leases, LeaseKeeper(leases), launch, wall_sleep, inbox, st.clock)  # wall: as above
    keep_awake()  # the laptop must not idle-sleep past the lease's TTL while the fixer holds it (host_slept)
    if not leases.take():
        return 0
    leases.register()
    session.start()
    return FixerOutcome(record, leases, inbox, st.clock).finish(session.verdict)
