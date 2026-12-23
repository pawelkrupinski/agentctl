# agentctl, part `batchplanfault`: a push batch whose hook plan could not be read for the ENVIRONMENT (a missing command, not a verdict) is held, read again after a delay, and noticed once
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable, Optional
from agentctl.procs import socket_host
from agentctl.ports import InboxSink
from agentctl.queue import hook_read
from agentctl.waitingdir import ChangeRecords, wlog
from agentctl.queuerebase import ChangeRebase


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


def plan_fault_notice(subject: str, fault: str) -> str:
    """The inbox line of a plan that cannot be read, twice, for the environment (one wording for a batch and a change)."""
    return (f"{subject}: HELD on {socket_host()}: the hook's plan cannot be read, twice ({fault}) -- a command or "
            "file the hook needs is missing from that host; it pushes once it is back, no re-check")


def hold_for_environment(it: dict[str, Any], fault: str, now: float, say: Callable[..., None], inbox: InboxSink) -> str:
    """The batch HELD in `pushing` (never re-checked, never rejected: an infra fault like a lost runner) while the hook's plan
    cannot be read for the environment: read again after PLAN_FAULT_DELAY; the second failure writes ONE inbox notice
    naming the host and the missing command. Each retry re-enters `pushing`, so its deadline does not assemble it again."""
    action, rec = plan_fault_step(it["data"].get(PLAN_FAULT_KEY), fault, now)
    if action != "wait":
        say("pushing", f"the hook's plan could not be read ({fault}): the machine's fault, held, read again in "
                       f"{int(PLAN_FAULT_DELAY)} s", **{PLAN_FAULT_KEY: rec})
    if action == "notify":
        line = plan_fault_notice(f"batch {it['id']}", fault)
        inbox.write("batch", line, [line], [], 1)
    return f"batch {it['id']}: its plan is unreadable (environment: {fault}): held"


class PlanFault(Exception):
    """The hook's plan could not be read for the ENVIRONMENT (a missing interpreter: exit 127): the machine's fault, not a
    verdict on the change."""

    def __init__(self, fault: str) -> None:
        super().__init__(fault)
        self.fault = fault


class ChangePlanHold:
    """A checked change's plan reads (queuerebase): an environment fault keeps the change `checked` -- no round, no re-check --
    read again after PLAN_FAULT_DELAY, the second failure writing ONE inbox notice (the batch path's step and wording)."""

    def __init__(self, d: str, st: Any, e: dict[str, Any], clock: Any, inbox: InboxSink) -> None:
        self.d, self.st, self.e, self.clock, self.inbox = d, st, e, clock, inbox

    def guarded(self, step: Callable[[str], Optional[str]], moved: str) -> Optional[str]:
        """step(moved), or `busy` while a fault inside the delay still holds the change, or when its plan read now fails."""
        prior = self.e.get(PLAN_FAULT_KEY)
        if prior and self.clock.time() - float(prior["at"]) < PLAN_FAULT_DELAY:
            return "busy"
        try:
            return step(moved)
        except PlanFault as fault:
            return self.hold(fault.fault)

    def read(self, hook: Any, tree: str, flag: str, paths: Any) -> Optional[list[str]]:
        """The hook's plan words, None when its own answer was unreadable; PlanFault when the machine is at fault."""
        read = hook_read(hook, tree, flag, paths)
        if read.words is None and read.fault:
            raise PlanFault(read.fault)
        return read.words

    def hold(self, fault: str) -> str:
        """The change held (outcome `busy`), the fault recorded and, at its second failure, noticed."""
        e = self.e
        action, rec = plan_fault_step(e.get(PLAN_FAULT_KEY), fault, self.clock.time())
        e[PLAN_FAULT_KEY] = rec
        ChangeRecords(self.st, self.d).save(e)
        wlog(self.d, f"{e['id']}: the hook's plan could not be read ({fault}): the machine's fault, held, read again in "
                     f"{int(PLAN_FAULT_DELAY)} s", self.clock.time())
        if action == "notify":
            line = plan_fault_notice(f"change {e['id']}", fault)
            self.inbox.write("land", line, [line], [], 1)
        return "busy"


def change_rebase(repo: str, d: str, e: dict[str, Any], tree: str, clock: Any, st: Any, *, inbox: InboxSink) -> ChangeRebase:
    """A checked change's rebase onto main, reading the hook's plan through its ChangePlanHold (the one place the two meet:
    queuerebase reaches the hold through a Protocol, queuediff composes the push through this)."""
    return ChangeRebase(repo, d, e, tree, clock, st, plan=ChangePlanHold(d, st, e, clock, inbox))
