# agentctl, part `ownerlaunch`: a family owner's wrapper started (`agentctl red owner --family F`, detached): its heartbeat claimed, its record written, the wrapper composed and run
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.statefile import read_record, write_json
from agentctl.procs import process_start
from agentctl.fixerknobs import knob_bg_poll
from agentctl.hostsleep import keep_awake
from agentctl.owners import owner_record_path
from agentctl.fixeridentity import FIXER_IDENTITY_ENV
from agentctl.fixerdispatchblock import claude_cli
from agentctl.ownerclaim import owner_claim_heartbeat
from agentctl.ownerwrapper import OwnerWrapper
from agentctl.ports import InboxSink
import os
import time
from typing import Any


def red_owner(a: Any, st: Any, *, inbox: InboxSink) -> int:
    """THE OWNER'S WRAPPER (detached; `agentctl red owner --family F`): see OwnerWrapper."""
    fam = a.family
    path = owner_record_path(fam)
    rec = read_record(path) or {}
    hb = owner_claim_heartbeat(st, fam, rec)
    if hb is None:
        return 0
    me = os.getpid()
    rec.update(pid=me, process_start=process_start(me))
    write_json(path, rec)
    keep_awake()  # the laptop must not idle-sleep past OWNER_TTL under a held heartbeat (host_slept)
    env = {k: v for k, v in os.environ.items() if k not in FIXER_IDENTITY_ENV and k != "AGENTCTL_DETACHED"}
    OwnerWrapper(st, fam, rec, hb, path=path, me=me, env=env, cli=claude_cli(), sleep=time.sleep,  # wall: waits on and times real processes
                 poll=knob_bg_poll(), inbox=inbox).run()
    return 0
