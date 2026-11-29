# agentctl, part `maintain`: `agentctl maintain`: the periodic pass -- the iOS simulators' sweep, the caches' expiry, the orphans' duty
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.timefmt import ts
from agentctl.notifier import notify
from agentctl.launchd import launch_agents_dir
from agentctl.beats import beat_age, write_beat
from agentctl.machine import MachineProbe
from agentctl.agewords import fmt_age
from typing import Any
import os
import sys
from agentctl.maintainmachine import ios_section, logs_section, reap_section, spotlight_section
from agentctl.maintainsweep import sweep_section
from agentctl.maintainstate import cache_section, orphans_section


def _watchdog_watch(a: Any) -> None:
    """The watchdog's watcher (design §15): it must have run within 5 min wherever its launchd job is installed."""
    write_beat("maintain")
    wd = beat_age("watchdog")
    if os.path.exists(os.path.join(launch_agents_dir(), "net.bitcashier.agentctl-watchdog.plist")) and (wd is None or wd > 300):
        notify("agentctl: the watchdog is not running", f"last ran {fmt_age(wd) + ' ago' if wd else 'never'}")
        print(f"== the watchdog last ran {fmt_age(wd) + ' ago' if wd else 'never'}: notified")


MAINTAIN_SECTIONS = (reap_section, logs_section, spotlight_section, ios_section, sweep_section, orphans_section,
                     cache_section)  # in the order of the pass


def cmd_maintain(a: Any, store: Any, machine: MachineProbe) -> int:
    """THE reaper (the owner, 2026-10-27: one service, not three): launchd net.bitcashier.agentctl-maintain runs it every
    15 min. Each pass: the reap (`orphans --kill --safe`: dead owners, stray wait loops, stuck sbt servers, stale JVMs);
    once a day, at the first pass from 09:00 local, the sweep. --dry-run lists and kills nothing."""
    if hasattr(sys.stdout, "reconfigure"):  # its log shows each step as it happens
        sys.stdout.reconfigure(line_buffering=True)
    print(f"== agentctl maintain {ts()}{' (DRY RUN)' if a.dry_run else ''}")
    if not a.dry_run:
        _watchdog_watch(a)
    for section in MAINTAIN_SECTIONS:
        section(a, store, machine)
    return 0


