# agentctl, part `govcmd`: agentctl gov: the governor's command line
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from agentctl.machine import MachineProbe
from agentctl.ports import TimeSource
from agentctl.clihandler import Handler
from agentctl.cpuspikes import gov_spikes_cmd
from agentctl.gov import LeaseBeat, gov_admit
from agentctl.govchecks import cmd_checks
from agentctl.goveviction import gov_evict_cmd
from agentctl.govroute import gov_route
from agentctl.govstats import gov_replay_cmd, gov_stats_cmd
from agentctl.govstatus import gov_capacity_cmd, gov_status_cmd
from agentctl.govusage import GOV_USAGE_MIN_WALL, gov_job_cores, gov_record_usage


# THE GOVERNOR'S FEATURES, for a caller in another repository (movies' scripts/jvm-gate.sh governor_bin, bitcashier's
# bin/gov-sbt): a stable line, never a grep of agentctl's source (2026-11-22 to -25: jvm-gate.sh grepped gov.py for
# `def cmd_gov` and `def gov_route`; a module split moved both, and movies took no ticket for three days).
GOV_FEATURES = ("admit", "cores", "route", "width", "grant")  # grant: `gov admit --min-cores` (THE GRANTED WIDTH)


def gov_probe(a: Any, machine: MachineProbe) -> int:
    print("agentctl governor: " + " ".join(GOV_FEATURES))
    return 0


def gov_admit_cmd(a: Any, machine: MachineProbe, *, leases: LeaseBeat, clock: TimeSource) -> int:
    t = gov_admit(a.cls, a.mem, a.label or "", kind=a.kind, fd=a.fd, ticket=a.ticket, wait=not a.try_,
                  force=a.force, pid=a.pid, cwd=a.cwd, cores=a.cores, job=a.job, min_cores=a.min_cores, machine=machine, leases=leases, clock=clock)
    return 0 if t else 1


def gov_usage_cmd(a: Any, machine: MachineProbe) -> int:
    rec = gov_record_usage(a.job, a.wall, a.cpu, a.load1, a.label or "", a.meter, machine=machine)
    print(f"{a.job}: {rec['cores']:g} cores over {a.wall:g} s" if rec else f"{a.job}: under {GOV_USAGE_MIN_WALL} s, not recorded")
    return 0


def gov_cores_cmd(a: Any, machine: MachineProbe) -> int:
    print(f"{gov_job_cores(a.job, a.cls, machine_cores=machine.cores()):g}")
    return 0


def gov_route_cmd(a: Any, machine: MachineProbe, *, clock: TimeSource) -> int:
    where, why = gov_route(a.job, a.cls, a.mem, machine=machine, now_=clock.time())
    print(f"{where}: {why}")
    return 0 if where == "ci" else 1


GOV_COMMANDS = {"probe": gov_probe, "usage": gov_usage_cmd, "cores": gov_cores_cmd, "replay": gov_replay_cmd}
CLOCKED_COMMANDS = {"route": gov_route_cmd, "evict": gov_evict_cmd, "capacity": gov_capacity_cmd, "status": gov_status_cmd,
                    "spikes": gov_spikes_cmd}


def gov_commands(clock: TimeSource) -> dict[str, Any]:
    """GOV_COMMANDS with `stats` bound to the clock its window is read back from."""
    return {**{name: partial(handler, clock=clock) for name, handler in CLOCKED_COMMANDS.items()}, **GOV_COMMANDS,
            "stats": partial(gov_stats_cmd, clock=clock)}


def cmd_gov(a: Any, machine: MachineProbe, *, leases: LeaseBeat, clock: TimeSource) -> int:
    """`agentctl gov <gcmd>`: `admit` waits holding the process's leases (renewed while it waits), `stats` reports a
    window back from the clock's now; the rest read."""
    if a.gcmd == "admit":
        return gov_admit_cmd(a, machine, leases=leases, clock=clock)
    handler = gov_commands(clock).get(a.gcmd)
    return handler(a, machine) if handler else 2


def gov_handlers(machine: MachineProbe, leases: LeaseBeat, clock: TimeSource) -> dict[str, Handler]:
    """The governor's commands by name: `gov` and `checks` (the check slots), the machine probe and the process's leases
    bound in."""
    return {"gov": lambda a: cmd_gov(a, machine, leases=leases, clock=clock), "checks": lambda a: cmd_checks(a, machine, clock)}
