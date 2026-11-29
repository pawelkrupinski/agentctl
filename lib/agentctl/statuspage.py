# agentctl, part `statuspage`: the read-only status page: its HTTP server on a daemon thread, its URL, `agentctl status` and `--open`
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import sys
from typing import Any
from agentctl.core import on_ci_runner
from agentctl.ciruns import CiRuns
from agentctl.clock import Clock
from agentctl.redfixinvariant import red_fix_liveness
from agentctl.statusrender import render_status
from agentctl.laptoproleholder import LAPTOP_ROLE_LEASE, standby_of
from agentctl.remotestore import store_unreachable_text
from agentctl.statusheader import status_header
from agentctl.statusopen import status_page_open


def cmd_status(a: Any, store: Any, *, clock: Clock, runs: CiRuns, tick_facts: dict[str, Any], production: dict[str, bool],
               identity_known: dict[Any, Any]) -> Any:
    if getattr(a, "open", False):
        return status_page_open()
    t = clock.time()
    h = status_header(t, probes=False)
    if a.line:  # THE STATUS LINE IS THE SNAPSHOT ALONE: no store RPC, no network (2026-11-22: 2-4.6 s, "gate ?")
        print(h["line"])
        return 0
    try:  # ONE MACHINE HOLDS THE LAPTOP ROLE (the role's lease: the first store read, bounded -- cli waited_on)
        standby = None if on_ci_runner() else standby_of(store.get(LAPTOP_ROLE_LEASE), t)
    except Exception as e:  # said, and the status from the snapshot all the same: never a hang, no more store reads
        print(store_unreachable_text(e), file=sys.stderr)
        print(render_status(h, t))
        return 0
    print((f"STANDBY: {standby}\n" if standby else "") + with_liveness(render_status(h, t), store, t, clock=clock, runs=runs, tick_facts=tick_facts,
                                                                                production=production, identity_known=identity_known))
    return 0


def with_liveness(text: str, store: Any, t: float, *, clock: Clock, runs: CiRuns, tick_facts: dict[str, Any],
                  production: dict[str, bool], identity_known: dict[Any, Any]) -> str:
    """`status`' text with the red-fix liveness line (redhold.py red_fix_liveness) under its first line, when there is one;
    a store that cannot be read says nothing here (the status line already says so)."""
    try:
        line = red_fix_liveness(store, t, clock=clock, runs=runs, tick_facts=tick_facts, production=production, identity_known=identity_known)
    except (Exception, SystemExit):
        line = None
    head, _, rest = text.partition("\n")
    return text if not line else f"{head}\n{line}\n{rest}"


