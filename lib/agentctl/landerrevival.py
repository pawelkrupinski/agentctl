# agentctl, part `landerrevival`: a culprit's lander revived: its session continued to fix forward
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.lander import lander_name
from agentctl.fixerland import red_dispatch
from agentctl.culpritrevert import blame_culprit
from agentctl.landerfallback import lander_fallback
from agentctl.landerbrief import lander_brief
from agentctl.landerplace import lander_worktree, launch_cwd, revived_transcript
from agentctl.landerrevived import announce_revived, record_revived
from agentctl.ports import InboxSink, ItemStore, RedUnit


class LanderRevival:
    """THE LANDER REVIVED, one stage a method: its session and transcript, a worktree to work in, the brief, the
    launch (red_dispatch), the red's record and the inbox line. A stage that cannot go on hands the red to a fresh
    fixer (lander_fallback), saying why."""

    def __init__(self, store: ItemStore, o_r: str, repo: str, off: dict[str, Any], took: dict[str, Any], u: RedUnit, b: dict[str, Any],
                 inbox: InboxSink, *, now: float) -> None:
        self.inbox, self.now = inbox, now
        self.store, self.o_r, self.repo, self.off, self.took, self.u, self.b = store, o_r, repo, off, took, u, b
        self.g = blame_culprit(b) or {}
        self.lander = self.g.get("lander") or {}

    def fall_back(self, failed: Any, why: str) -> Any:
        return lander_fallback(self.store, self.o_r, self.repo, self.off, self.took, self.u,
                               dict(self.b, revive_failed=failed), why, self.now, inbox=self.inbox)

    def dispatch(self, brief: dict[str, Any], wt: Any, cwd: Any) -> tuple[bool, str]:
        resume = {"worktree": wt, "note": None, "launch_cwd": cwd}
        if not self.lander.get("agent"):
            resume["session"] = brief["session"]
        return red_dispatch(self.o_r, self.repo, dict(self.u, lander=brief, blame_note=None),
                            why=f"tier lander: {lander_name(self.lander)} revived", resume=resume,
                            lease=self.off["lease"], took=self.took, inbox=self.inbox, now=self.now)

    def revive(self) -> Any:
        sid = self.lander.get("session")
        tr = revived_transcript(self.lander, sid)
        if not sid:
            return self.fall_back("no session recorded", "no lander session")
        if not tr:
            why = f"its transcript is gone ({self.lander.get('transcript') or 'session ' + sid[:8]})"
            return self.fall_back(why, why)
        wt, moved, why = lander_worktree(self.repo, self.u, self.lander)
        if not wt:
            return self.fall_back(why, why)
        brief = lander_brief(self.g, self.b, self.u, sid, tr, wt, moved)
        cwd = launch_cwd(self.lander, wt)
        ok, msg = self.dispatch(brief, wt, cwd)
        if not ok:
            return self.fall_back(msg, f"revival failed ({msg[:120]})")
        record_revived(self.store, self.off, self.b, brief, wt)
        return True, announce_revived(self.inbox, self.u, self.lander, brief, wt)


def lander_revive(store: ItemStore, o_r: str, repo: str, off: dict[str, Any], took: dict[str, Any], u: RedUnit, b: dict[str, Any],
                  inbox: InboxSink, now: float) -> tuple[bool, str]:
    """THE LANDER REVIVED, under the red's lease (tier `lander`): its own Claude session resumed in its worktree
    (`claude --bg --resume <session>`, launched in the session's own cwd); a SUBAGENT -- which has no session of its own
    to resume -- as a session in its worktree that reads its transcript first. Told the red run, the failing step and
    lines (ci-why), that its change was reverted, and to fix it, rebase, re-apply it with the fix and land again. No
    session, its transcript gone, no worktree to work in, or the launch refused: a fresh fixer (lander_fallback)."""
    return LanderRevival(store, o_r, repo, off, took, u, b, inbox, now=now).revive()
