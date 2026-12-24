# agentctl, part `maintain`: `agentctl maintain`: the periodic pass -- the iOS simulators' sweep, the caches' expiry, the orphans' duty
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.timefmt import iso_at
from agentctl.notifier import notify
from agentctl.launchd import launch_agents_dir
from agentctl.beats import beat_age, write_beat
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, RunsReader
from agentctl.agewords import fmt_age
from functools import partial
from typing import Any, Callable
import io
import os
import sys
from agentctl.maintainmachine import ios_section, logs_section, reap_section, spotlight_section
from agentctl.maintainsweep import sweep_section
from agentctl.maintainstate import cache_section, orphans_section
from agentctl.caches import MainLooks


def _watchdog_down(installed: bool, beat_age_s: float | None) -> bool:
    """The watchdog's agent is installed and its beat is older than five minutes (or was never written)."""
    return installed and (beat_age_s is None or beat_age_s > 300)


def _watchdog_watch(a: Any) -> None:
    """The watchdog's watcher (design §15): it must have run within 5 min wherever its launchd job is installed."""
    write_beat("maintain")
    wd = beat_age("watchdog")
    if _watchdog_down(os.path.exists(os.path.join(launch_agents_dir(), "net.bitcashier.agentctl-watchdog.plist")), wd):
        ran = f"{fmt_age(wd)} ago" if wd else "never"
        notify("agentctl: the watchdog is not running", f"last ran {ran}")
        print(f"== the watchdog last ran {ran}: notified")


def maintain_sections(inbox: InboxSink, looks: MainLooks, runs: RunsReader) -> tuple[Callable[[Any, Any, MachineProbe], None], ...]:
    """The pass's sections, in its order, the inbox writer bound in where a section tells the inbox (the sweep's
    throttles and CI reader in the sweep's)."""
    return (reap_section, logs_section, spotlight_section, partial(ios_section, inbox=inbox),
            partial(sweep_section, looks=looks, runs=runs),
            partial(orphans_section, inbox=inbox), cache_section)


def cmd_maintain(a: Any, store: Any, machine: MachineProbe, inbox: InboxSink, *, looks: MainLooks, runs: RunsReader) -> int:
    """THE reaper (the owner, 2026-10-27: one service, not three): launchd net.bitcashier.agentctl-maintain runs it every
    15 min. Each pass: the reap (`orphans --kill --safe`: dead owners, stray wait loops, stuck sbt servers, stale JVMs);
    once a day, at the first pass from 09:00 local, the sweep. --dry-run lists and kills nothing."""
    if isinstance(sys.stdout, io.TextIOWrapper):  # its log shows each step as it happens
        sys.stdout.reconfigure(line_buffering=True)
    print(f"== agentctl maintain {iso_at(store.clock())}{' (DRY RUN)' if a.dry_run else ''}")
    if not a.dry_run:
        _watchdog_watch(a)
    for section in maintain_sections(inbox, looks=looks, runs=runs):
        section(a, store, machine)
    return 0


