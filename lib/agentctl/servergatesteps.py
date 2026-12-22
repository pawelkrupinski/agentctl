# agentctl, part `servergatesteps`: the server tick's gate steps: the gate summary, the red-time gauge, the red tick and the recovery tick
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Sequence
from agentctl.cistate import snapshot_gate_reds
from agentctl.conditionregistry import ConditionRegistry
from agentctl.clock import Clock
from agentctl.ciruns import CiRuns
from agentctl.machine import MachineProbe
from agentctl.ports import InboxSink, LeaseSet, MetaItemStore, SleepSource
from agentctl.recovery import maybe_recovery_tick
from agentctl.redtickrun import maybe_red_tick
from agentctl.gatepublish import maybe_publish_gate
from agentctl.caches import MainLooks


def gate_is_red_now() -> bool:
    return bool(snapshot_gate_reds())


def track_red_time(st: MetaItemStore, red: bool, now_: float | None = None) -> float:
    """meta red_accum: the seconds main has been red, summed (the W1 gauge leaves them out of a change's age)."""
    now_ = now_ if now_ is not None else st.clock()
    last = float(st.meta_get("red_accum_at") or 0)
    acc = float(st.meta_get("red_accum") or 0)
    if red and last:
        acc += max(0.0, min(now_ - last, 600))
        st.meta_set("red_accum", acc)
    st.meta_set("red_accum_at", now_)
    return acc


def gate_steps(repo: str, store: Any, registry: ConditionRegistry, clock: Clock, *, blocker: dict[str, Any], bounded: dict[str, Any],
               flow_bounds: dict[Any, Any], inbox: InboxSink, lander_landed_at: dict[Any, Any], link_reads: dict[Any, Any], sleeps: SleepSource,
               machine: MachineProbe, main_fetched: dict[Any, Any], missing_row_said: set[str], never_green_at: dict[Any, Any],
               others_said: dict[Any, Any], ran_at: dict[str, float], retired: dict[Any, Any], runs: CiRuns,
               trailer_fixes: dict[Any, Any], looks: MainLooks, leases: LeaseSet) -> Sequence[tuple[str, Callable[[], Any]]]:
    """The tick's steps over the gate: its summary, the red-time gauge, the red tick and the recovery registry."""
    return (("gate summary", lambda: maybe_publish_gate(
                repo, store, registry, blocker=blocker, inbox=inbox, link_reads=link_reads, sleeps=sleeps, lander_landed_at=lander_landed_at,
                main_fetched=main_fetched, trailer_fixes=trailer_fixes, clock=clock, runs=runs, machine=machine, bounded=bounded,
                ran_at=ran_at, flow_bounds=flow_bounds, retired=retired, missing_row_said=missing_row_said,
                never_green_at=never_green_at, looks=looks, leases=leases)),
            ("red time", lambda: track_red_time(store, gate_is_red_now())),
            ("red tick", lambda: maybe_red_tick(
                repo, store, registry, blocker=blocker, bounded=bounded, clock=clock, inbox=inbox, lander_landed_at=lander_landed_at,
                link_reads=link_reads, sleeps=sleeps, machine=machine, main_fetched=main_fetched, missing_row_said=missing_row_said,
                never_green_at=never_green_at, others_said=others_said, ran_at=ran_at, retired=retired, runs=runs,
                trailer_fixes=trailer_fixes, looks=looks, leases=leases)),
            ("recovery", lambda: maybe_recovery_tick(store, registry, clock.time(), ran_at, inbox=inbox)))
