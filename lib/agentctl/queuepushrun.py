# agentctl, part `queuepushrun`: a rebased change's push under the landing lock: joined to `waiting` behind a red, or pushed with the push's bounds and verified on main
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.core import git, remote, dir_exists
from agentctl.gating import mark_gate_dirty
from agentctl.onmain import landed_state
from agentctl.landwatch import start_watch
from agentctl.landpatterns import RACE, REDGATE
from agentctl.landrun import push_argv, push_bounds, run_watched, tool_env
from agentctl.queueslots import queue_verdict, set_change
from agentctl.queuepushfailed import PushFailure
from agentctl.ports import InboxSink, LeaseSet


class ChangePush:
    """One checked, rebased change's push: what it is pushed as (`rebase`: its base, head, where it was checked, the checks
    its hook may skip), joined to `waiting` by `gate` or pushed and verified."""

    def __init__(self, repo: str, d: str, e: dict[str, Any], tree: str, rebase: Any, clock: Any, st: Any, gate: Any, *, inbox: InboxSink,
                 leases: LeaseSet) -> None:
        self.inbox, self.leases = inbox, leases
        self.repo, self.d, self.e, self.tree, self.clock, self.st, self.gate = repo, d, e, tree, clock, st, gate
        self.base, self.head, self.where, self.skip = rebase.base, rebase.head, rebase.where, rebase.skip
        self.log_path = os.path.join(d, f"check-{e['id']}")

    def wait_or_push(self) -> str:
        """Joined to `waiting` behind main's red when it must wait, else pushed."""
        joined, tools_only_known_red = self.gate.join_or_clear(self.base, self.head)
        return "joined" if joined else self._push(tools_only_known_red)

    def _push(self, tools_only_known_red: bool = False) -> str:
        e, head = self.e, self.head
        past = " (tools-only, failing only as main's gate fails: not held behind that red)" if tools_only_known_red else ""
        set_change(self.st, self.d, e, "pushing", cause="tools-only-known-red" if tools_only_known_red else "pushing",
                   data={"rechecks": e["rechecks"]} if e.get("rechecks") else None,
                   event={"text": f"{e['id']}: pushing {head[:10]}{past}"})
        pushed_at = self.clock.time()
        env = self._push_env()
        rc, out = run_watched(push_argv(remote(), head), self.tree, env, self.log_path, "push", **push_bounds(), leases=self.leases)
        git(self.repo, "fetch", "--quiet", remote(), "main", check=False)
        if landed_state(self.repo, f"refs/remotes/{remote()}/main", head).landed:  # verify: on main, whatever rc said (unknown: the rc decides)
            return self._landed(pushed_at)
        if rc is not None and (RACE.search(out or "") or REDGATE.search(out or "")):
            set_change(self.st, self.d, e, "checked", cause="pushing",
                       event={"text": f"{e['id']}: the push raced or met a red gate: tried again"})
            return "checked"
        return PushFailure(self.repo, self.d, e, self.clock, self.st, inbox=self.inbox).told(rc, out)

    def _push_env(self) -> dict[str, str]:
        env: dict[str, str] = tool_env()
        if self.e.get("remote_run"):  # the hook takes ci-runner's pass once GitHub confirms it (remote checks)
            env["PREPUSH_REMOTE_RUN"] = str(self.e["remote_run"])
        if self.skip:  # fully checked on an older base, the combined tree verified: the hook judges the red gate only
            env["PREPUSH_SKIP"] = " ".join(self.skip)
        return env

    def _landed(self, pushed_at: float) -> str:
        e, head = self.e, self.head
        mark_gate_dirty()
        queue_verdict(self.st, self.d, e, "landed", f"LANDED {head} (queued {e['id']}, checked {self.where})", code=0,
                      landed_sha=head, pushed_at=pushed_at)
        close = None if e.get("keep_worktree") else e["worktree"]
        start_watch(self.st, self.repo, head, pushed_at, worktree=e["worktree"],
                    close=close if close and dir_exists(close) else None, session=e.get("session"))
        return "landed"
