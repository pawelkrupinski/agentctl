# agentctl, part `serverreportsteps`: the server tick's closing steps: the timeline, the quiet deadlines and the stats pass
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any
from typing import Callable, Sequence
from agentctl.statemachines import StaleVersion, TerminalState, machine_state, open_items
from agentctl.clock import Clock
from agentctl.repos import slug
from agentctl.waitingdir import logged, wlog
from agentctl.timelinecmd import timeline_step
from agentctl.stats import maybe_stats_pass
from agentctl.checkpoll import remote_run_jobs
from agentctl.ports import InboxSink, ItemStore
from agentctl.exceptionreview import exception_review_step


# WHO MOVES EACH MACHINE PAST ITS DEADLINE (2026-11-12, issue 20261111T124954-ec04bd: `issue` and `lander` had a
# deadline and no tick, so AgentctlItemsPastDeadline fired for days). Every machine is named here with the step that
# fires its on_deadline; test_machines refuses a machine that is not. QUIET_DEADLINE_TYPES are the machines whose
# deadline exit is a quiet retirement nobody else ticks: tick_quiet_deadlines moves them.
DEADLINE_TICKS = {"change": "tick_changes", "batch": "tick_batch", "watch": "tick_watches", "hold": "tick_land_hold",
                  "red": "red_tick", "branch-red": "settle_branch_reds", "condition": "recovery_tick",
                  "issue": "tick_issues", "lander": "tick_quiet_deadlines", "explorer-flip": "tick_quiet_deadlines",
                  "revert": "tick_reverts", "exception-review": "tick_exception_reviews", "rework": "tick_exception_reviews",
                  "silence": "tick_quiet_deadlines", "scheduled_health": "tick_quiet_deadlines"}


QUIET_DEADLINE_TYPES = tuple(k for k, v in DEADLINE_TICKS.items() if v == "tick_quiet_deadlines")


def _expire(st: Any, typ: Any, it: Any, t: Any) -> Any:
    """Move item it to its deadline state when it is past it (an info event); the line saying so, else None."""
    spec = machine_state(typ, it["state"])
    if spec.terminal or it["deadline"] > t:
        return None
    try:
        st.transition(typ, it["id"], spec.on_deadline, it["version"],
                      event={"cause": "timeout", "text": f"{typ} {it['id']}: {it['state']} past its deadline -> {spec.on_deadline}",
                             "severity": "info"})
    except (StaleVersion, TerminalState):
        return None
    return f"{typ} {it['id']}: {spec.on_deadline}"


def tick_quiet_deadlines(st: ItemStore, now_: float | None = None) -> list[str]:
    """The reconciler's step: each lander record past its 14 days goes `gone` (blame reads landings that recent) and
    each forgotten explorer flip `closed`, an info event apiece (no inbox entry, no notification). Returns what it did."""
    t = now_ if now_ is not None else st.clock()
    did: list[str] = []
    for typ in QUIET_DEADLINE_TYPES:
        for it in open_items(st, typ):
            line = _expire(st, typ, it, t)
            if line:
                did.append(line)
    return did


def owner_summary(line: str, sinks: list[str], *, inbox: InboxSink) -> None:
    """The weekly time-sinks summary, to the owner's inbox."""
    inbox.write("analyze", line, [line], sinks, 0)


def report_steps(repo: str, d: str, shared: Callable[[Callable[[], Any]], Callable[[], Any]], clock: Clock,
                 store: Any, inbox: InboxSink) -> Sequence[tuple[str, Callable[[], Any]]]:
    """The tick's closing steps: the timeline, the quiet deadlines, the exception reviews and the stats pass."""
    return (("timeline", lambda: logged(d, timeline_step(store, clock.time(), partial(owner_summary, inbox=inbox),
                                                         lambda run: remote_run_jobs(slug(repo), run), clock.sleep), clock.time())),
            ("quiet deadlines", lambda: [wlog(d, f"tick: {x}", clock.time()) for x in tick_quiet_deadlines(store)]),
            ("exception reviews", lambda: [wlog(d, f"tick: {x}", clock.time())  # exceptionreview.py: landed escapes to a reviewer
                                           for x in exception_review_step(store, repo, clock.time(), inbox=inbox)]),
            ("stats", shared(lambda: maybe_stats_pass(repo, d, clock, store))))
