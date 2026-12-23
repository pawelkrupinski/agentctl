# agentctl, part `queuepushfailed`: a change's failed push: back to checked, tried again later each time; a STALLED condition past PUSH_ATTEMPTS_MAX
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from agentctl.core import remote
from agentctl.networksignatures import TRANSIENT_PUSH
from agentctl.waitingdir import wlog
from agentctl.queueslots import PUSH_ATTEMPTS_MAX, set_change
from agentctl.conditions import open_condition, probe_git_fetch, run_probe
from agentctl.waiting import tail_of
from agentctl.ports import InboxSink


class PushFailure:
    """One change's failed push, told: the entry back to checked with its attempt counted, and a STALLED condition on the
    git route once it failed PUSH_ATTEMPTS_MAX times."""

    def __init__(self, repo: str, d: str, e: dict[str, Any], clock: Any, st: Any, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.repo, self.d, self.e, self.clock, self.st = repo, d, e, clock, st

    def told(self, rc: Optional[int], out: Optional[str]) -> str:
        """Back to checked, tried again later each time; past PUSH_ATTEMPTS_MAX a STALLED condition on the git route."""
        e = self.e
        n = e.get("push_attempts", 0) + 1
        why = "the push stalled" if rc is None else ((TRANSIENT_PUSH.search(out or "") or [None])[0]
                                                     or f"the push failed (exit {rc})")
        set_change(self.st, self.d, e, "checked", cause="pushing", data={"push_attempts": n},
                   event={"text": f"{e['id']}: {why}: push attempt {n}",
                          "severity": "escalate" if n >= PUSH_ATTEMPTS_MAX else "info",
                          "audience": {"worktree": e.get("worktree")}},
                   push_attempts=n, retry_after=self.clock.time() + min(60 * 2 ** n, 1800))
        wlog(self.d, f"{e['id']}: {why} (push attempt {n}); its tail: {tail_of(out or '')[:300]}", self.clock.time())
        if n >= PUSH_ATTEMPTS_MAX:
            open_condition("STALLED", f"STALLED: the push of {e['id']} failed {n} times ({why}); it is tried again "
                                      f"when git can read {remote()}/main", run_probe(probe_git_fetch, {"repo": self.repo}),
                           [], key=f"push-failing-{e['id']}", command="land", cwd=e.get("worktree"),
                           tail=(out or "").splitlines()[-15:], store=self.st, inbox=self.inbox)
        return "checked"
