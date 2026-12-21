# agentctl, part `fixerlaunch`: the `claude --bg` command a dispatched fixer's session starts with, and the environment it starts in
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.repos import red_repo_of
from agentctl.fixersession import SESSION_DENIED_TOOLS, fixer_label
from agentctl.fixerdispatchblock import claude_cli, interactive_mode
from agentctl.redrepos import red_owner_only
from agentctl.sessionroll import fixer_rollover
from agentctl.redland import sync_brief
from agentctl.fixeridentity import FIXER_IDENTITY_ENV
from agentctl.fixerprompt import fixer_prompt
from agentctl.fixertask import OWNER_ONLY_DENIED
from typing import Any


class FixerLaunch:
    """How one fixer run's background session is launched: the claude binary, the session's label and its argv."""

    def __init__(self, record: Any, st: Any, environ: Any) -> None:
        self.record, self.st, self.environ = record, st, environ
        self.rec = record.rec
        self.cli = claude_cli()
        self.label = fixer_label(self.rec)

    def command(self) -> Any:
        """The `claude --bg` argv and the environment it starts in."""
        rec, wt = self.rec, self.rec["worktree"]
        u = {"workflow": rec["workflow"], "job": rec.get("job"), "jobs": rec.get("jobs"), "kind": rec.get("kind") or "test",
             "line": rec.get("line"), "flake": rec.get("flake"), "diagnosis": rec.get("diagnosis"),
             "orphan": rec.get("orphan"), "refuted": rec.get("refuted"), "predicts": rec.get("predicts"),
             "prior_work": rec.get("prior_work"), "repo_note": rec.get("repo_note"), "old_note": rec.get("old_note"),
             "run": {"number": rec["run"], "databaseId": rec.get("run_id"), "headSha": rec.get("head_sha")},
             "repo": rec.get("repo"), "blame_note": rec.get("blame_note"), "lander": rec.get("lander"),
             "decision": rec.get("decision"), "record": self.record.path}
        prompt = fixer_prompt(u, wt, sync_brief(), fixer_rollover(self.st, rec))  # its resumed session past its context: fresh
        argv = [self.cli, "--bg", prompt, "--permission-mode", interactive_mode(), "--permission-prompts", "none",
                "-n", self.label, "--disallowedTools", *SESSION_DENIED_TOOLS]
        if red_owner_only(red_repo_of(rec)):  # an owner-only repo's fixer: no landing, no push, no deploy (red_owner_rules)
            argv += list(OWNER_ONLY_DENIED)
        if rec.get("resume") and rec.get("resumed_from"):
            argv += ["--resume", rec["resumed_from"]]
        if rec.get("effort"):  # a deep investigation
            argv += ["--effort", rec["effort"]]
        # NO FIXER IDENTITY IN THE SESSION'S ENVIRONMENT: `claude --bg` may start the claude daemon with it, and every
        # later background session -- other fixers', the owner's -- inherits the daemon's (2026-10-29: the daemon spawned
        # by #2473 fixer-5's wrapper named them all 'red-fixer-2473'). The prompt names the record; the session binds to it.
        env = {k: v for k, v in self.environ.items() if k not in FIXER_IDENTITY_ENV and k != "AGENTCTL_DETACHED"}  # an agent
        return argv, env
