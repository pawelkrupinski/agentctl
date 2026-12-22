# agentctl, part `maintainsweep`: the maintain section of the daily sweep: forced, or at the first pass from the sweep hour when today's has not run
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
import datetime as dt
import argparse
from agentctl.statefile import read_record, write_json
from agentctl.clock import epoch_now
from agentctl.timefmt import ts
from agentctl.tickknobs import MAINTAIN_SWEEP_HOUR, knob_sweep_hour
from agentctl.machine import MachineProbe
from agentctl.paths import state_root
from agentctl.sweepcmd import SWEEP_IDLE_DAYS, cmd_sweep
from agentctl.caches import MainLooks
from agentctl.ports import RunsReader


def sweep_section(a: Any, store: Any, machine: MachineProbe, *, looks: MainLooks, runs: RunsReader) -> None:
    """The daily sweep: forced, or at the first pass from the sweep hour when today's has not run."""
    path = state_root("maintain.json")
    st = read_record(path) or {}
    local = dt.datetime.fromtimestamp(epoch_now())
    today, hour = local.date().isoformat(), local.hour
    if a.sweep or (st.get("sweep") != today and hour >= int(knob_sweep_hour())):
        print("== sweep (daily)")
        rc = cmd_sweep(argparse.Namespace(repo=None, idle_days=SWEEP_IDLE_DAYS, dry_run=a.dry_run, no_report=a.dry_run), store, machine, looks=looks, runs=runs)
        if not a.dry_run:
            write_json(path, {**st, "sweep": today, "sweep_rc": rc, "sweep_at": ts()})
    else:
        print(f"== sweep: done today ({st.get('sweep_at')})" if st.get("sweep") == today else
              f"== sweep: from {MAINTAIN_SWEEP_HOUR:02d}:00")
