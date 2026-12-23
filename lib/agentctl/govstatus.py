# agentctl, part `govstatus`: agentctl gov status and gov capacity: the totals, every live ticket and waiter, the evictable servers, the pressure; the capacity in one line
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.machine import MachineProbe
from agentctl.ports import TimeSource
from agentctl.govtickets import gov_tickets
from agentctl.govbudget import checks_cap, gov_budget
from agentctl.govfits import gov_capacity, gov_charged, gov_committed, gov_ramp
from agentctl.govknobs import knob_gov_cpu_factor
from agentctl.pressure import gov_machine, pressure_report
from agentctl.govwaiters import gov_waiters
from agentctl.goveviction import idle_servers


def ticket_line(t: dict[str, Any]) -> str:
    """One live ticket: its class, memory, cores, job, label, pid, since and checkout."""
    return (f"  {t.get('class'):<7} {t.get('mem'):>4} GB {float(t.get('cores') or 0):>4g} cores  "
            f"{t.get('job') or t.get('kind'):<9} {t.get('label')}  pid {t.get('pid')}  since {t.get('since')}  "
            f"{t.get('cwd')}")


def gov_status(machine: MachineProbe, now_: float) -> int:
    """`agentctl gov status`: the totals, every live ticket and waiter, the cores outside any ticket, the evictable
    servers and the pressure."""
    tickets, m = gov_tickets(), gov_machine(machine, now_)
    cap = knob_gov_cpu_factor() * m["cores"]
    print(f"governor: {len(tickets)} admitted, {gov_committed(tickets):.1f}/{gov_budget(m['ram_gb']):.0f} GB committed, "
          f"{gov_charged(tickets):g}/{cap:g} cores charged, {gov_ramp(tickets):.0f} GB still growing; free {m['free'] if m['free'] is None else round(m['free'], 1)} "
          f"GB, pressure {m['pressure']}%, load {m['load1']:.1f}/{m['cores']} cores; check cap {checks_cap(m['ram_gb'])}")
    for t in tickets:
        print(ticket_line(t))
    capacity = gov_capacity(tickets, m)
    outside = capacity["measured"] - capacity["charged"]
    if outside >= 1:  # what no ticket accounts for: a runner outside the governed fan-out, or a ticket undercharged
        print(f"  outside any ticket: {outside:.1f} of {capacity['measured']:.1f} busy cores")
    for w in gov_waiters({}):
        print(f"  WAITING {w.get('class'):<7} {w.get('mem'):>4} GB {float(w.get('cores') or 0):>4g} cores  "
              f"{w.get('label')}  pid {w.get('pid')}")
    idle = idle_servers()
    if idle:
        print("evictable: " + ", ".join(f"{os.path.basename(r)} ({int(i // 60)} min)" for i, r, _p in idle))
    why, summary = pressure_report(machine, now_)
    print(f"pressure: {why} -- holds all but red fixes [{summary}]" if why else f"pressure: none [{summary}]")
    return 0


def gov_status_cmd(a: Any, machine: MachineProbe, *, clock: TimeSource) -> int:
    return gov_status(machine, clock.time())


def gov_capacity_cmd(a: Any, machine: MachineProbe, *, clock: TimeSource) -> int:
    tickets = gov_tickets()
    cap = gov_capacity(tickets, gov_machine(machine, clock.time()))
    print(f"{cap['state']}: {cap['busy']:.1f} of {cap['cores']} cores busy ({cap['charged']:g} charged, "
          f"{cap['measured']:.1f} measured, load {cap['load1']:.1f}); {len(tickets)} admitted, "
          f"{len(gov_waiters({}))} waiting")
    return 0
