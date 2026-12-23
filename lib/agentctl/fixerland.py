# agentctl, part `fixerland`: how a fixer is dispatched and told to land: the land brief, one dispatch of a fixer for a red
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
import os
from typing import Any
from agentctl.core import on_ci_runner
from agentctl.paths import reds_dir
from agentctl.redrepos import red_is_other, red_repo_tag
from agentctl.laptoproleholder import laptop_role_standby
from agentctl.fixerspawn import spawn_fixer
from agentctl.fixerdispatchrecord import dispatch_env, dispatch_record
from agentctl.fixerworktree import dispatch_worktree
from agentctl.fixertold import announce, name_wrapper
from agentctl.ports import InboxSink


# HOW A FIXER LANDS (2026-11-16, Main #2515: the fixer wrapped `agentctl land` in `timeout -s KILL` twice, then ran
# scripts/hooks/pre-push itself; neither verdict came within its 180-min turn).
LAND_BRIEF = (" `~/bin/agentctl land` QUEUES your fix like every change (red fixes go first, checked on the CI tier), runs "
              "the 45-s fast precheck in the foreground -- a trailer or rule it refuses is your NOT LANDED at once: fix "
              "it and land again -- then waits for the queue's verdict itself, bounded, and prints LANDED <sha> or NOT "
              "LANDED: <why>. Run it with run_in_background=true and act on its last line. Never wrap it in `timeout` "
              "(a kill leaves your change queued without you), and never run scripts/hooks/pre-push yourself: the "
              "queue's checks are the landing checks.")


def red_dispatch(o_r: Any, repo: Any, u: Any, why: Any = "by hand", resume: Any = None, effort: Any = None, lease: Any = None,
                 took: Any = None, extra: Any = (), store: Any = None, *, inbox: InboxSink, now: float) -> Any:
    """Start a headless fixer for red u under its taken lease: a fresh worktree <clone>-wt-red-<run> off origin/main
    (resume: the same worktree and session), then a detached `agentctl red fixer` that runs `claude -p` there, renews
    the lease by its progress, and releases it with its verdict. (ok, message)."""
    standby = None if on_ci_runner() else laptop_role_standby(store)
    if standby:  # ONE MACHINE HOLDS THE LAPTOP ROLE (storeapi.py): a standby machine starts no fixer
        return False, f"NOT DISPATCHED: {standby}"
    return RedDispatch(o_r, repo, u, why, resume, effort, lease, took, extra, store, inbox=inbox, now=now).run()


class RedDispatch:
    """One dispatch of a fixer for a red (red_dispatch): its directory and record, the worktree it works in (the
    resumed one, the previous fixer's, or a fresh one), the lease it carries and the wrapper that is told of it."""

    def __init__(self, o_r: Any, repo: Any, u: Any, why: Any, resume: Any, effort: Any, lease: Any, took: Any, extra: Any,
                 store: Any, *, inbox: InboxSink, now: float) -> None:
        self.inbox, self.now = inbox, now
        self.o_r, self.repo, self.u, self.why, self.resume = u.get("repo") or o_r, repo, u, why, resume
        self.effort, self.lease, self.took, self.extra, self.store = effort, lease, took or {}, extra, store
        self.num = u["run"].get("number")

    def run(self) -> Any:
        d = reds_dir(red_repo_tag(self.o_r, self.num))
        os.makedirs(d, exist_ok=True)
        k = 1 + len(glob.glob(os.path.join(d, "fixer*.json")))
        rec_path = os.path.join(d, "fixer.json" if k == 1 else f"fixer-{k}.json")
        tree = dispatch_worktree(self.repo, self.u, self.resume, self.num, self.now)
        if tree.worktree is None:
            return False, tree.refusal
        rec = dispatch_record(self.u, self.num, self.why, tree.resume, tree.cont, self.effort, self.lease, self.took,
                              self.extra, d, k, tree.worktree, self.now)
        if red_is_other(self.o_r):
            rec["repo"] = self.o_r
        p = spawn_fixer(self.repo, d, rec_path, rec, tree.worktree, dispatch_env(self.o_r, self.num, self.took, self.extra))
        name_wrapper(self.store, self.lease, self.took, p, d, tree.worktree)
        return True, announce(self.u, self.num, self.why, tree.cont, rec, p, tree.worktree, self.now, inbox=self.inbox)
