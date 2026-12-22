# agentctl, part `redtickrun`: the red tick bounded from the processor's duties and the publish cycle
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.tickknobs import knob_assign_bound, knob_step_bound
from agentctl.redknobs import knob_red_tick
from agentctl.core import print_error, run_bounded
from agentctl.repos import slug
from agentctl.redblock import gate_unread_spell
from agentctl.redtickothers import red_tick_others
from agentctl.ports import CheckRegistry, InboxSink, LeaseSet, RedStore, RunsReader, SleepSource, Snapshot, TimeSource, GovernedMachine
from agentctl.redtickrepo import red_tick_repo
from agentctl.caches import MainLooks


def maybe_red_tick(repo: str, store: RedStore, registry: CheckRegistry, *,
                  blocker: dict[str, Any], bounded: dict[str, Any], clock: TimeSource, inbox: InboxSink,
                  lander_landed_at: dict[Any, Any], link_reads: dict[Any, Any], sleeps: SleepSource, machine: GovernedMachine,
                  main_fetched: dict[Any, Any], missing_row_said: set[str], never_green_at: dict[Any, Any],
                  ran_at: dict[str, float], retired: dict[Any, Any], runs: RunsReader, trailer_fixes: dict[Any, Any], others_said: dict[str, tuple[str, float]],
                  looks: MainLooks, leases: LeaseSet) -> None:
    """At most every RED_TICK_INTERVAL s, from the processor's duties. Bounded; never fatal."""
    if clock.time() - ran_at.get("red tick", 0.0) < knob_red_tick():

        return

    def work() -> None:
        try:
            red_tick_repo(repo, store, registry, blocker=blocker, bounded=bounded, clock=clock, inbox=inbox,
                          lander_landed_at=lander_landed_at, link_reads=link_reads, sleeps=sleeps, machine=machine, main_fetched=main_fetched,
                          missing_row_said=missing_row_said, never_green_at=never_green_at, ran_at=ran_at, retired=retired,
                          runs=runs, trailer_fixes=trailer_fixes, looks=looks, leases=leases)
        except (Exception, SystemExit) as e:
            print_error(f"red tick: skipped ({str(e).replace('agentctl: ', '')[:200]})")
            try:
                gate_unread_spell(slug(repo), str(e)[:200], store, clock.time(), inbox=inbox)
            except (Exception, SystemExit) as spell_error:
                print_error(f"red tick: the gate spell was not recorded ({str(spell_error)[:160]})")
        red_tick_others(store, registry, force=False, blocker=blocker, clock=clock, inbox=inbox, lander_landed_at=lander_landed_at,
                        link_reads=link_reads, sleeps=sleeps, main_fetched=main_fetched, missing_row_said=missing_row_said,
                        never_green_at=never_green_at, others_said=others_said, ran_at=ran_at, retired=retired, runs=runs,
                        trailer_fixes=trailer_fixes, looks=looks)  # the other watched repos (red-repos.json); never fatal, never the primary's gate spell
    if not run_bounded("red-tick", work, knob_step_bound(), bounded):
        print_error("red tick: still running from an earlier cycle (the loop goes on)")


def red_tick_bounded(repo: str, store: RedStore, registry: CheckRegistry, snap: Snapshot, *,
                  blocker: dict[str, Any], bounded: dict[str, Any], clock: TimeSource, inbox: InboxSink,
                  lander_landed_at: dict[Any, Any], link_reads: dict[Any, Any], sleeps: SleepSource, machine: GovernedMachine,
                  main_fetched: dict[Any, Any], missing_row_said: set[str], never_green_at: dict[Any, Any],
                  ran_at: dict[str, float], retired: dict[Any, Any], runs: RunsReader, trailer_fixes: dict[Any, Any], looks: MainLooks, leases: LeaseSet) -> None:
    """The red tick on a gate snapshot the publish cycle read, bounded (a dispatch's worktree checkout finishes on the tick's own thread)."""
    if not run_bounded("red-tick", lambda: red_tick_repo(
            repo, store, registry, snap, clock=clock, runs=runs, ran_at=ran_at, retired=retired, bounded=bounded,
            machine=machine, inbox=inbox, blocker=blocker, link_reads=link_reads, sleeps=sleeps, lander_landed_at=lander_landed_at,
            main_fetched=main_fetched, missing_row_said=missing_row_said, never_green_at=never_green_at,
            trailer_fixes=trailer_fixes, looks=looks, leases=leases), knob_assign_bound(), bounded):
        print_error("red tick: still running; the gate line is published meanwhile")
