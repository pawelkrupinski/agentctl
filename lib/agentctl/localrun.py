# agentctl, part `localrun`: the hook run on a recheck tree: over what changed since main's first red, every check but the failing ones skipped
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
from typing import Collection
from agentctl.core import git, print_error, remote
from agentctl.gitrepo import commit_known
from agentctl.paths import reds_dir
from agentctl.redunits import local_red
from agentctl.landrun import run_watched, tool_env
from agentctl.checkslot import check_slot
from agentctl.ports import InboxSink, LeaseSet, GovernedMachine, TimeSource


def recheck_base(repo: str) -> str:
    """The main the red FIRST appeared on (first_main; the record's `main` moves with every recheck): the checks judge what
    changed since (shellcheck fails only on warnings a change ADDS, so against an empty base the whole tree would
    count). Unknown to this clone: a commit on the empty tree."""
    firsts = [str(c.get("first_main") or "") for c in (local_red().get("checks") or {}).values()]
    old_main = next((f for f in firsts if f and commit_known(repo, f)), "")
    if old_main:
        return old_main
    empty = git(repo, "hash-object", "-t", "tree", "-w", "--stdin", input="").strip()
    return git(repo, "commit-tree", empty, "-m", "agentctl recheck base").strip()


def recheck_in_tree(repo: str, main: str, hook: str, tree: str, base: str, synth: str, failing: Collection[str],
                    machine: GovernedMachine, *, inbox: InboxSink, leases: LeaseSet, clock: TimeSource) -> tuple[int | None, str]:
    """The hook of the recheck tree over base..synth with every check but the failing ones skipped: (rc, output)."""
    log_path = reds_dir("local", "recheck.log")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    tree_hook = os.path.join(tree, os.path.relpath(hook, repo))
    print_error(f"local checks were recorded on an older main: rechecking {', '.join(failing)} on {remote()}/main {main[:10]}")
    with check_slot(repo, f"local recheck {main[:10]}", "check", machine=machine, inbox=inbox, leases=leases, clock=clock) as slot:
        env = {**slot.env(tool_env()), "PREPUSH_BASELINE_DIR": "",
               "PREPUSH_SKIP": " ".join(c for c in hook_checks(tree_hook) if c not in failing)}
        rc, out = run_watched([tree_hook, "--checks-only", f"{base}..{synth}"],
                              tree, env, log_path, "recheck", sampler=slot.sample, leases=leases)
        slot.done(rc, out)
    return rc, out


def hook_checks(hook_path: str) -> list[str]:
    """The check words a repo's pre-push hook knows: each `check_<name>()` it defines and each word its code tests with
    `skipped <word>` (comments aside). [] when there is no hook. A local recheck skips all of them but the failing ones
    (slots.recheck_local; 2026-11-22: a hand-copied list named three checks the hook had dropped and missed fifteen)."""
    try:
        with open(hook_path) as f:
            text = f.read()
    except OSError:
        return []
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    names = set(re.findall(r"^check_([a-z0-9_]+)\s*\(\)", code, re.M)) | set(re.findall(r"\bskipped ([a-z0-9_]+)\b", code))
    return sorted(names)
