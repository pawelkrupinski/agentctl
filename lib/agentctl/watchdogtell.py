# agentctl, part `watchdogtell`: `agentctl watchdog`'s telling of a violation: one notification per episode, a condition opened when its misses say so
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Dict
import re
from agentctl.statefile import write_json
from agentctl.watchknobs import knob_watchdog_misses, knob_watchdog_retell
from agentctl.notifier import notify
from agentctl.paths import state_root
from agentctl.conditions import open_condition
from agentctl.escalationtable import FIXER_AT_WORK
from agentctl.alertroute import ALERT_SELF_HEALING_INVARIANTS
from agentctl.invariantw2 import watchdog_state
from agentctl.ports import InboxSink


EPISODE_ID = re.compile(r"\b\d{8}-\d{6}-[\w.-]+")


def episode_subject(detail: str) -> str:
    """What an invariant's violation is about: the first queue id it names, else its text with the numbers out."""
    m = EPISODE_ID.search(detail or "")
    return m.group(0) if m else re.sub(r"\d+(?:\.\d+)?", "#", detail or "")


def new_episode(st: Dict[str, Any], wid: str, detail: str, t: float) -> bool:
    """Whether invariant wid's violation `detail` is a new episode -- another subject, or the last telling of this one
    over WATCHDOG_RETELL ago --, recorded in the watchdog's state `st` (told: {wid: [subject, at]}) when it is."""
    told: dict[str, list[Any]] = dict(st.get("told") or {})
    subject = episode_subject(detail)
    last: list[Any] = told.get(wid) or [None, 0]
    if last[0] == subject and t - float(last[1]) < knob_watchdog_retell():
        return False
    told[wid] = [subject, t]
    st["told"] = told
    write_json(state_root("watchdog.json"), {**watchdog_state(), "told": told})
    return True


def tell_violation(st: Dict[str, Any], wid: str, detail: str, cond: object, heals: bool, t: float) -> None:
    """Notify invariant wid's violation as its condition opens -- not a self-healing one's (told once past its bound),
    not one whose red's fixer is at work (escalationtable.py RED-COVERED), and once per episode (new_episode)."""
    if _tellable(cond, heals, detail):
        _tell_new_episode(st, wid, detail, t)


def _tellable(cond: object, heals: bool, detail: str) -> bool:
    return not cond and not heals and FIXER_AT_WORK not in detail


def _tell_new_episode(st: Dict[str, Any], wid: str, detail: str, t: float) -> None:
    if new_episode(st, wid, detail, t):
        notify(f"agentctl watchdog: {wid}", detail[:220])


def report_violation(wid: Any, r: Any, cond: Any, st: Any, missed: Any, clock: Any, store: Any, *, inbox: InboxSink) -> Any:
    """HYSTERESIS (THE ALERT MODEL, 2026-11-04: W5/WM/W7 fired 31 times in a week on a single missed beat, each cleared
    by itself): a self-healing invariant opens its condition only at WATCHDOG_MISSES consecutive misses, and is told to
    the owner only once open past its bound (alerts.py: the notifier, ESCALATED). An open one is RE-DESCRIBED each pass
    (2026-11-16: invariant-W1.6 named a change landed 6 h before, while another one violated W1): its text, escalations
    and the ESCALATED line say what violates it now."""
    heals = wid in ALERT_SELF_HEALING_INVARIANTS
    if cond or not heals or missed >= knob_watchdog_misses():
        open_condition("INVARIANT", f"INVARIANT {wid} violated: {r.detail}", r, [], key=f"invariant-{wid}",
                       command="watchdog", store=store, inbox=inbox)
        tell_violation(st, wid, r.detail, cond, heals, clock.time())
