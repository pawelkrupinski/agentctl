# agentctl, part `batchplanfault`: a push batch whose hook plan could not be read for the ENVIRONMENT (a missing command, not a verdict) is held, read again after a delay, and noticed once
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Optional
from agentctl.procs import socket_host
from agentctl.ports import InboxSink


PLAN_FAULT_DELAY = 120.0  # seconds between two reads of a plan whose read failed for the environment
PLAN_FAULT_KEY = "plan_fault"


def plan_fault_step(prior: Optional[dict[str, Any]], fault: str, now: float) -> tuple[str, dict[str, Any]]:
    """(what the tick does, the record kept) for a plan read that failed for the ENVIRONMENT (pure): `wait` before the
    delay is out (nothing written), the first fault and the later ones `retry`, the second `notify` once."""
    if prior is None:
        return "retry", {"n": 1, "at": now, "fault": fault, "notified": False}
    if now - float(prior["at"]) < PLAN_FAULT_DELAY:
        return "wait", prior
    n = int(prior["n"]) + 1
    notify = n >= 2 and not prior.get("notified")
    return ("notify" if notify else "retry"), {**prior, "n": n, "at": now, "fault": fault, "notified": prior.get("notified") or notify}


def hold_for_environment(it: dict[str, Any], fault: str, now: float, say: Callable[..., None], inbox: InboxSink) -> str:
    """The batch HELD in `pushing` (never re-checked, never rejected: an infra fault like a lost runner) while the hook's plan
    cannot be read for the environment: read again after PLAN_FAULT_DELAY; the second failure writes ONE inbox notice
    naming the host and the missing command. Each retry re-enters `pushing`, so its deadline does not assemble it again."""
    action, rec = plan_fault_step(it["data"].get(PLAN_FAULT_KEY), fault, now)
    if action != "wait":
        say("pushing", f"the hook's plan could not be read ({fault}): the machine's fault, held, read again in "
                       f"{int(PLAN_FAULT_DELAY)} s", **{PLAN_FAULT_KEY: rec})
    if action == "notify":
        line = (f"batch {it['id']}: HELD on {socket_host()}: the hook's plan cannot be read, twice ({fault}) -- a command or "
                "file the hook needs is missing from that host; the batch pushes once it is back, no re-check")
        inbox.write("batch", line, [line], [], 1)
    return f"batch {it['id']}: its plan is unreadable (environment: {fault}): held"
