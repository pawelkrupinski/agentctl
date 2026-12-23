# agentctl, part `fixerlandlook`: one look at a fixer's worktree under land as you go: the nudge, the escalation, the recovery
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from contextlib import suppress
from typing import Any
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import iso_at
from agentctl.fixerknobs import knob_fixer_unlanded_escalate, knob_fixer_unlanded_nudge
from agentctl.core import remote
from agentctl.paths import tilde
from agentctl.fixersession import fixer_label
from agentctl.fixerresume import unlanded_commits
from agentctl.fixertold import told_unlanded
from agentctl.ports import InboxSink
from agentctl.timefmt import local_hhmm


class FixerLandWatch:
    """One fixer's worktree under LAND AS YOU GO: its unlanded commits, the RED-NUDGE.md at FIXER_UNLANDED_NUDGE, the
    escalation at FIXER_UNLANDED_ESCALATE, the state (`<record>.land.json`) both clear once the commits are on main."""

    def __init__(self, rec: Any, t: Any, *, inbox: InboxSink) -> None:
        self.inbox = inbox
        self.rec, self.t, self.wt = rec, t, rec.get("worktree")
        self.state_path, self.state, self.label = rec["path"] + ".land.json", {}, ""

    def step(self) -> Any:
        """What this look at the fixer did, as report lines."""
        self.state = read_record(self.state_path) or {}
        left = unlanded_commits(self.wt)
        self.label = fixer_label(self.rec)
        if left is None:  # git cannot compare: nothing is proved landed, the nudge state and an escalation stand
            return []
        if not left:
            return self._landed()
        oldest = min((at for _s, at in left if at), default=self.t)
        out = self._due(len(left), int((self.t - oldest) // 60), ", ".join(s_[:10] for s_, _ in left[:8]), self.t - oldest)
        write_json(self.state_path, self.state)
        return out

    def _landed(self) -> Any:
        """Everything is on main: the state and the nudge go; an escalated fixer is told it recovered."""
        if not self.state:
            return []
        for x in (self.state_path, os.path.join(self.wt, "RED-NUDGE.md")):
            with suppress(OSError):
                os.unlink(x)
        if self.state.get("escalated_at"):
            told_unlanded(f"RECOVERED: {self.label}: its commits are on main ({tilde(self.wt)})", self.wt, urgent=False, inbox=self.inbox)
        return [f"{self.label}: everything landed"]

    def _due(self, count: Any, mins: Any, shas: Any, age: Any) -> Any:
        """The nudge once the oldest is FIXER_UNLANDED_NUDGE old, else the escalation after a nudge."""
        st = self.state
        if age >= knob_fixer_unlanded_nudge() and not st.get("nudged_at"):
            return [self._nudge(count, mins, shas)]
        if st.get("nudged_at") and not st.get("escalated_at") and \
                age >= knob_fixer_unlanded_escalate():
            return [self._escalate(count, mins, shas)]
        return []

    def _nudge(self, count: Any, mins: Any, shas: Any) -> Any:
        with open(os.path.join(self.wt, "RED-NUDGE.md"), "w") as f:
            f.write(f"LAND NOW (agentctl, {iso_at(self.t)}): {count} commit(s) here are not on {remote()}/main, the oldest "
                    f"{mins} min old ({shas}). Land each verified step with `~/bin/agentctl land` (Fixes-Red lands on "
                    f"red); if one is not ready, say why in `agentctl red claim {self.rec.get('run')} --note`. Delete this "
                    "file once they are queued.\n")
        self.state["nudged_at"] = self.t
        return f"{self.label}: nudged ({count} commit(s) unlanded for {mins} min)"

    def _escalate(self, count: Any, mins: Any, shas: Any) -> Any:
        line = (f"RED ESCALATE: {self.label}: {count} commit(s) unlanded for {mins} min in {tilde(self.wt)} "
                f"({shas}), nudged at {local_hhmm(self.state['nudged_at'])}: land them or stop it")
        told_unlanded(line, self.wt, urgent=True, inbox=self.inbox)
        self.state["escalated_at"] = self.t
        return line
