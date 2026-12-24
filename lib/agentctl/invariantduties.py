# agentctl, part `invariantduties`: the watchdog's duty invariants: the processor beats (W5), notifications and events get through (WN, W6, W8), the sync and maintain keep up (W7, WM), and the store's skew (WU)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import contextlib
from typing import Any, Callable, Generator
from agentctl.answer import CannotTell
from agentctl.statemachines import change_exits_unannounced
from agentctl.clock import Clock
from agentctl.watchknobs import knob_w5_max, knob_w6_max, knob_w7_max, knob_w8_window, knob_wm_max
from agentctl.core import host_role, path_exists
from agentctl.launchd import SERVICE_LABEL, launch_agents_dir
from agentctl.agewords import fmt_age
from agentctl.beats import beat_age
from agentctl.invariantinputs import InvariantInputs
from agentctl.tunnelunresponsive import inv_wu
from agentctl.escalationnotify import notify_failure


@contextlib.contextmanager
def store_readable() -> Generator[None, None, None]:
    """The store reads inside it: a failure is no verdict about the duty (CannotTell), never a violation."""
    try:
        yield
    except Exception as e:
        raise CannotTell(f"cannot read the store ({str(e)[:120]})")


def inv_w5(clock: Clock, st: Any) -> Any:
    """W5: the processor's duties beat within W5_MAX (only where the processor service is installed)."""
    if not path_exists(os.path.join(launch_agents_dir(), f"{SERVICE_LABEL}.plist")):
        return True, "no processor service here"
    return w5_verdict(beat_age("processor"), knob_w5_max())


def w5_verdict(age: float | None, limit: float) -> tuple[bool, str]:
    """W5's verdict on the processor's last beat `age` s ago (None: it never beat: no verdict)."""
    if age is None:
        raise CannotTell("no processor beat yet (a processor from before the watchdog)")
    return age < limit, f"the processor's duties beat {int(age)} s ago"


def inv_wn(clock: Clock, st: Any) -> Any:
    """WN: the owner's notifications get through -- the notifier's last delivery did not fail on both channels
    (terminal-notifier and the osascript fallback). Raised once, naming the cause and the owner's fix for the channel
    that failed (notify_fix: a timeout is the load's, not a permission); cleared by the notifier's next delivery that
    gets through (or nothing left undelivered)."""
    with store_readable():
        f = notify_failure(st)
    if not f:
        return True, "notifications reach the owner"
    return False, (f"notifications cannot reach the owner ({str(f.get('cause'))[:200]}; {f.get('pending', '?')} waiting): "
                   f"{f.get('fix') or 'see the cause'}")


def inv_w6(clock: Clock, st: Any) -> Any:
    """W6: no escalation event left unnotified for over W6_MAX (the notifier's delivery, from the store). While the
    delivery itself is broken (WN) that is WN's one condition, not a count of every escalation waiting behind it."""
    limit = knob_w6_max()
    with store_readable():
        due, ran, t = w6_read(st, limit)
    return w6_verdict(due, ran, t, limit)


def w6_read(st: Any, limit: float) -> tuple[list[Any], float, float]:
    """(the escalations left unnotified for over `limit` s, when the notifier last ran (0: never), now), read from the
    store; CannotTell while the notifier cannot deliver at all (WN's)."""
    if notify_failure(st):
        raise CannotTell("the notifier cannot deliver (see WN)")
    t, ran = st.clock(), float(st.meta_get("notifier_ran_at", 0) or 0)
    return w6_overdue(st.events(after=max(0, int(st.meta_get("notifier_seq", 0) or 0) - 500), limit=5000), t, limit), ran, t


def w6_overdue(events: list[Any], t: float, limit: float) -> list[Any]:
    """The escalations among `events` left unnotified for over `limit` s at t."""
    return [e for e in events if e["severity"] == "escalate" and not e.get("notified_at") and t - e["at"] > limit]


def w6_verdict(due: list[Any], ran: float, t: float, limit: float) -> Any:
    """A PASS THAT LEFT IT UNTOLD IS LATE (invariant-W6.23, 2026-11-30): escalations raised while the notifier could not
    run (the store tunnel down, the loop asleep) wait for its next pass (ran: the last one's time, 0: never stamped);
    that silence is WU's or W5's, not W6's."""
    late = [e for e in due if not ran or ran - e["at"] > limit]
    if due and not late:
        raise CannotTell(f"the notifier has not run for {fmt_age(t - ran)}: {len(due)} escalation(s) wait for its next pass")
    return not late, (f"{len(late)} escalation(s) not notified: {str(late[0].get('text'))[:100]}" if late
                      else "every escalation was notified")


def inv_w7(clock: Clock, st: Any) -> Any:
    """W7 (phase 2, the sync role only): the laptop's sync keeps up with ci-runner's events -- no event older than
    W7_MAX is still past its projector cursor (meta projector_seq). The store not answering is no verdict (the tunnel
    and ci-runner have their own conditions). Raised and cleared by this same check, as an INVARIANT condition."""
    if host_role() != "sync":
        return True, "no sync here (the server)"
    with store_readable():
        behind = st.events(after=int(st.meta_get("projector_seq", 0) or 0), limit=1)
    return w7_verdict(behind, clock.time(), knob_w7_max())


def w7_verdict(behind: list[Any], now: float, limit: float) -> tuple[bool, str]:
    """W7's verdict on the events past the sync's projector cursor (`behind`, the oldest first, at most one read)."""
    if not behind:
        return True, "the sync is up to date with the event feed"
    age = now - float(behind[0]["at"])
    return age <= limit, f"the sync is behind ci-runner's events: #{behind[0]['seq']} unprojected for {fmt_age(age)}"


def inv_w8(clock: Clock, st: Any) -> Any:
    """W8: no change item left the queue (landed, rejected, superseded, cancelled) without an event addressed to its
    author's inbox -- Store.transition completes every such event (change_exit_event); this catches a writer around it.
    Looks at the items closed within W8_WINDOW, so it clears itself once a stray one ages out (and the fix lands)."""
    with store_readable():
        silent = change_exits_unannounced(st, st.clock() - knob_w8_window())
    return not silent, (f"{len(silent)} change(s) left the queue with no inbox entry: {', '.join(silent[:3])}"
                        if silent else "every change that left the queue told its author")


def inv_wm(clock: Clock, st: Any) -> Any:
    """WM: maintain (the reaper; the watchdog's own watcher) ran within WM_MAX."""
    if not path_exists(os.path.join(launch_agents_dir(), "net.bitcashier.agentctl-maintain.plist")):
        return True, "no maintain service here"
    return wm_verdict(beat_age("maintain"), knob_wm_max())


def wm_verdict(age: float | None, limit: float) -> tuple[bool, str]:
    """WM's verdict on maintain's last beat `age` s ago (None: it never beat: no verdict)."""
    if age is None:
        raise CannotTell("no maintain beat yet")
    return age < limit, f"maintain last ran {fmt_age(age)} ago"


# each invariant of this part is checked as fn(inputs): ONE signature for the table, its own parameters bound here
DUTY_INVARIANTS: dict[str, Callable[[InvariantInputs], Any]] = {
    "W5": lambda i: inv_w5(i.clock, i.store), "W6": lambda i: inv_w6(i.clock, i.store),
    "W7": lambda i: inv_w7(i.clock, i.store), "W8": lambda i: inv_w8(i.clock, i.store),
    "WM": lambda i: inv_wm(i.clock, i.store),
    "WN": lambda i: inv_wn(i.clock, i.store), "WU": lambda i: inv_wu(i.clock, i.store)}
