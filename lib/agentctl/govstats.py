# agentctl, part `govstats`: agentctl gov stats and gov replay: the admissions log reported: each class's waits, the jobs' measured cores, the evictions, the day's admissions again under the cores rule
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import datetime as dt
import os
from typing import Any
from agentctl.core import attempt
from agentctl.machine import MachineProbe
from agentctl.govtickets import admit_rows, gov_dir
from agentctl.govusage import gov_job_cores, gov_measured_cores, gov_usage
from agentctl.govclass import GOV_CLASSES
from agentctl.govknobs import knob_gov_cpu_factor
from agentctl.govroute import gov_replay
from agentctl.govchecks import cmd_checks
from agentctl.percentile import pct
from agentctl.ports import TimeSource
from agentctl.cpusamplefiles import sample_lines, samples_path
from agentctl.cpuspikes import parse_samples, repeated_lines, spikes_report, window_lines


def _live_cores(jobs: Any) -> str:
    return ", ".join(f"{label} {cores:g}" for label, cores in jobs) or "-"


def gov_replay_cmd(a: Any, machine: MachineProbe) -> int:
    """`gov replay --at T`: the admissions around T, as admitted and under the cores rule."""
    at = dt.datetime.fromisoformat(a.at.replace("Z", "+00:00")).timestamp()
    rows = [r for r in admit_rows() if abs(float(r.get("at", r.get("end", 0))) - at) <= 12 * 3600]
    cap = knob_gov_cpu_factor() * (a.cores or machine.cores())
    res = gov_replay(rows, cap, at, a.hold * 60)
    print(f"replay at {a.at} (cap {cap:g} cores; a ticket with no end record held {a.hold:g} min):")
    print(f"  as admitted:    {len(res['old'])} live, {sum(c for _, c in res['old']):g} cores: {_live_cores(res['old'])}")
    print(f"  the cores rule: {len(res['new'])} live, {sum(c for _, c in res['new']):g} cores: {_live_cores(res['new'])}; "
          f"{len(res['waiting'])} waiting: {_live_cores(res['waiting'])}")
    print(f"  peak cores live: {res['old_peak']:g} as admitted, {res['new_peak']:g} under the rule; p50 wait "
          f"{res['old_wait_p50'] / 60:.0f} min as admitted, {res['new_wait_p50'] / 60:.0f} min under the rule")
    return 0


def _admit_waits(days: int, now: float) -> None:
    """The stats table of the admissions of the last `days` days: a row per class that admitted any."""
    cutoff = now - days * 86400
    rows = [r for r in admit_rows() if r.get("at", 0) >= cutoff]
    print(f"{'class':>7} {'admits':>6} {'p50 wait':>9} {'p90 wait':>9} {'waited>1m':>9}")
    for cls in GOV_CLASSES:
        rs = [r for r in rows if r.get("class") == cls]
        if rs:
            w = [r.get("waited", 0) for r in rs]
            print(f"{cls:>7} {len(rs):>6} {pct(w, .5):>8.0f}s {pct(w, .9):>8.0f}s {sum(1 for x in w if x > 60):>9}")


def _measured_cores(days: int, machine_cores: int, now: float) -> None:
    """A line per job with usage records: its runs and the cores it is charged."""
    usage = gov_usage(days, now)
    for job in sorted({r["job"] for r in usage if r.get("job")}):
        m_ = gov_measured_cores(job, usage, machine_cores=machine_cores)
        print(f"cores {job}: {sum(1 for r in usage if r.get('job') == job)} runs, charged "
              f"{gov_job_cores(job, machine_cores=machine_cores):g} ({'measured p75' if m_ is not None else 'default'})")


def gov_stats_cmd(a: Any, machine: MachineProbe, clock: TimeSource) -> int:
    now = clock.time()
    rc = cmd_checks(argparse.Namespace(ccmd="stats", days=a.days), machine, clock)
    _admit_waits(a.days, now)
    _measured_cores(a.days, machine.cores(), now)
    ev = attempt(lambda: sum(1 for l in open(os.path.join(gov_dir(), "gov.log")) if " evicted " in l), 0, catch=(OSError,))
    print(f"evictions (all time): {ev}")
    return rc


def gov_spikes_cmd(a: argparse.Namespace, machine: MachineProbe, *, clock: TimeSource) -> int:
    """`agentctl gov spikes`: the sustained CPU episodes of the last --hours (cpuspikes.py); exit 2 with no samples."""
    live = samples_path()
    now = clock.time()
    if a.label:
        since = now - a.hours * 3600 * a.windows
        samples = parse_samples(sample_lines((live + ".1", live)), since)
        print("\n".join(window_lines(admit_rows(), samples, a.label, now, a.hours, a.windows)))
        return 0
    since = now - a.hours * 3600
    samples = parse_samples(sample_lines((live + ".1", live)), since)
    print("\n".join(spikes_report(samples, a.min_cores, a.min_minutes) + repeated_lines(admit_rows(), since)))
    return 0 if samples else 2
