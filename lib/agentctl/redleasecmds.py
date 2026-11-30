# agentctl, part `redleasecmds`: the red subcommands that move a lease or a block: unblock, owner-push, claim, beat, release, unblame, each printing its lines and returning its exit code
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
import sys
from agentctl.statefile import read_record
from agentctl.repos import default_repo, red_repo_conf, red_repo_of, scan_repo_for, slug
from agentctl.fixerrecords import agent_name, own_fixer_record_path
from agentctl.ports import InboxSink, RunsReader
from agentctl.fixerblockers import in_fixer
from agentctl.redtargets import red_targets
from agentctl.redunblock import red_unblock
from agentctl.blamerecords import blame_withdraw


def red_command_repo(a: Any) -> str:
    """The repo a `red <sub>` names (`--repo`; the fixer and owner commands take their own), else the default one."""
    return slug(a.repo) if getattr(a, "repo", None) and a.rcmd not in ("fixer", "owner") else default_repo()


# A FIXER OF AGENTCTL'S OWN RED IS ITS EDITOR (issue 20261128T184031-1bad3a): red-repos.json dispatches a fixer for
# agentctl's tests.yml reds and tells it to push with `python3 devtools/selfpush.py` from its worktree, while ~/bin's
# pre-commit refused every red fixer's commit ("a fixer never edits ~/bin: file an issue") -- red 364's fix sat
# uncommitted in its worktree. That refusal is for the fixers of OTHER repos' reds; a fixer whose red's repo pushes with
# `selfpush` is agentctl's own maintainer for that red, held by the same worktree rule (the hook refuses the main
# checkout) and the same push gate as any.
def fixes_agentctl_itself(rec: Any) -> bool:
    """Is fixer record rec a fixer of a red whose repo pushes with `selfpush` (agentctl's own)?"""
    conf = red_repo_conf(red_repo_of(rec)) if rec else None
    return bool(conf and conf.get("push") == "selfpush")


def red_am_fixer() -> Any:
    """`agentctl red am-fixer`: 0 inside a dispatched red fixer -- known by its session's binding or record, else (no
    Claude session) its fixer environment (74e2ec5's in_fixer) -- printing who; 1 for anybody else, and for a fixer of
    agentctl's own red (fixes_agentctl_itself), which edits agentctl in its worktree."""
    path = own_fixer_record_path()
    if fixes_agentctl_itself(read_record(path) if path else None):
        print(f"a fixer of agentctl's own red ({path}): it commits in its worktree and pushes with selfpush",
              file=sys.stderr)
        return 1
    if in_fixer():
        print(agent_name() or own_fixer_record_path() or "a red fixer")
        return 0
    return 1


def red_cmd_unblock(a: Any, st: Any, o_r: Any, *, runs: RunsReader) -> Any:
    rc, lines = red_unblock(st, o_r, a.run, a.why, runs=runs)
    print("\n".join(lines))
    return rc


def red_cmd_unblame(a: Any, st: Any, o_r: Any, *, runs: RunsReader, inbox: InboxSink) -> Any:
    items = red_targets(st, o_r, a.run, create=False, runs=runs)
    if not items:
        print(f"NOT WITHDRAWN: #{a.run} names no red")
        return 1
    rc = 0
    for it in items:
        ok, line = blame_withdraw(st, it, a.why, scan_repo_for(o_r, None), inbox=inbox)
        print(line)
        rc = rc or (0 if ok else 1)
    return rc
