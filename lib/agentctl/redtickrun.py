# agentctl, part `redtickrun`: the red tick run per repo: the primary's under its lock, bounded from the processor's duties
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.tickknobs import knob_assign_bound, knob_step_bound
from agentctl.redknobs import knob_red_tick
from agentctl.core import print_error, run_bounded
from agentctl.repos import gated_repo, slug
from agentctl.cistate import ci_state_load
from agentctl.redblock import gate_unread_spell
from agentctl.localrecheck import recheck_local
from agentctl.redtick import _red_lock, red_tick
from agentctl.redtickothers import red_tick_others


def red_tick_repo(repo, store, registry, snap=None, dispatch=False, *, blocker, bounded, clock, inbox, lander_landed_at, link_reads,
                  machine, main_fetched, missing_row_said, never_green_at, ran_at, retired, runs, trailer_fixes):
    o_r = slug(repo)
    if not gated_repo(o_r):
        return []
    with _red_lock:
        ran_at["red tick"] = clock.time()
        recheck_local(repo, wait=False, machine=machine, threads=bounded, inbox=inbox)

        acts = red_tick(store, o_r, repo, snap or ci_state_load(o_r), dispatch=dispatch, registry=registry, blocker=blocker, clock=clock,
                       inbox=inbox, lander_landed_at=lander_landed_at, link_reads=link_reads, main_fetched=main_fetched,
                       missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs,
                       trailer_fixes=trailer_fixes)
    for line in acts:
        print_error(f"red: {line}")
    return acts


def maybe_red_tick(repo, store, registry, *, blocker, bounded, clock, inbox, lander_landed_at, link_reads, machine, main_fetched,
                   missing_row_said, never_green_at, others_said, ran_at, retired, runs, trailer_fixes):
    """At most every RED_TICK_INTERVAL s, from the processor's duties. Bounded; never fatal."""
    if clock.time() - ran_at.get("red tick", 0.0) < knob_red_tick():

        return

    def work() -> None:
        try:
            red_tick_repo(repo, store, registry, blocker=blocker, bounded=bounded, clock=clock, inbox=inbox,
                          lander_landed_at=lander_landed_at, link_reads=link_reads, machine=machine, main_fetched=main_fetched,
                          missing_row_said=missing_row_said, never_green_at=never_green_at, ran_at=ran_at, retired=retired,
                          runs=runs, trailer_fixes=trailer_fixes)
        except (Exception, SystemExit) as e:
            print_error(f"red tick: skipped ({str(e).replace('agentctl: ', '')[:200]})")
            try:
                gate_unread_spell(slug(repo), str(e)[:200], store, inbox=inbox)
            except (Exception, SystemExit) as spell_error:
                print_error(f"red tick: the gate spell was not recorded ({str(spell_error)[:160]})")
        red_tick_others(store, registry, force=False, blocker=blocker, clock=clock, inbox=inbox, lander_landed_at=lander_landed_at,
                        link_reads=link_reads, main_fetched=main_fetched, missing_row_said=missing_row_said,
                        never_green_at=never_green_at, others_said=others_said, ran_at=ran_at, retired=retired, runs=runs,
                        trailer_fixes=trailer_fixes)  # the other watched repos (red-repos.json); never fatal, never the primary's gate spell
    if not run_bounded("red-tick", work, knob_step_bound(), bounded):
        print_error("red tick: still running from an earlier cycle (the loop goes on)")


def red_tick_bounded(repo, store, registry, snap, *, blocker, bounded, clock, inbox, lander_landed_at, link_reads, machine,
                     main_fetched, missing_row_said, never_green_at, ran_at, retired, runs, trailer_fixes):
    """The red tick on a gate snapshot the publish cycle read, bounded (a dispatch's worktree checkout finishes on the tick's own thread)."""
    if not run_bounded("red-tick", lambda: red_tick_repo(
            repo, store, registry, snap, clock=clock, runs=runs, ran_at=ran_at, retired=retired, bounded=bounded,
            machine=machine, inbox=inbox, blocker=blocker, link_reads=link_reads, lander_landed_at=lander_landed_at,
            main_fetched=main_fetched, missing_row_said=missing_row_said, never_green_at=never_green_at,
            trailer_fixes=trailer_fixes), knob_assign_bound(), bounded):
        print_error("red tick: still running; the gate line is published meanwhile")
