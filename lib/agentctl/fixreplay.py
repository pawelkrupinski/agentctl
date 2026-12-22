# agentctl, part `fixreplay`: FIX REPLAY: a fix's claimed replays (its trailers) and agentctl's own run of them at base and head
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import shutil
import subprocess
from collections.abc import Callable
from typing import Any
from agentctl.procrunner import process_runner
from agentctl.escalationtable import re
from agentctl.redknobs import knob_fix_replay_timeout
from agentctl.core import git, pid_alive, print_error
from agentctl.gitrepo import commit_message
from agentctl.trailers import commit_trailers, trailer_values
from agentctl.paths import state_root
from agentctl.statefile import read_text_or, write_json
from agentctl.redrepos import red_workflow_policy
from agentctl.landrun import tool_env


# FIX REPLAY (2026-11-19, Alert backtest #1-#5, 5254bffda9d2): seven fixes landed and were refuted, one per run of the
# backtest -- each fixer landed a guess the nightly then refuted, though the backtest replays cheaply over ci-runner's
# Prometheus snapshot. A workflow whose RED_WORKFLOWS_FILE row names a `replay` command (`{run}`: the red's failing run
# id) holds its fixers to it: a `Fixes-Red:` landing for such a red must carry, in one of its commits, the trailer
# `Fix-Replay: <that command> base=FAIL head=PASS` -- the replay run at origin/main and at the fix. Outside the gate
# that is a WARNING only (policy `fix-replay-outside`: the owner, 2026-11-20, "enforce for gate reds").
#
# GATE REDS (the owner, 2026-11-20: "3 approve and enforce for gate reds"; policy `fix-replay`): a `Fixes-Red:` naming
# a red of the gate (Main, Identity model convergence, Identity takes: the red's `gate`) must carry `Fix-Replay:
# <command>` -- the narrowest command that fails where the red fails -- which AGENTCTL RUNS, at origin/main and at the
# rebased fix, each in a throwaway detached worktree (run_fix_replays, the laptop's land: where the JVM is): it counts
# only when it sees base=FAIL head=PASS, and the proof rides with the submission (`replays`) for the server's check.
# The escape hatch, for a red that genuinely cannot replay (infra, a CI-only race): `Fix-Replay: none — <why>`, a
# SPECIFIC reason (30+ characters, no "n/a", "flaky" or "can't"), in the message's final trailer block (where git reads
# it), listed in the owner's weekly report like the coupling exemptions (movies scripts/ci/fix_replay_exemptions.py,
# the Coupling exemptions workflow).
FIX_REPLAY_TRAILER = re.compile(r"(?i)^Fix-Replay:\s*(.+?)\s+base=(FAIL|PASS)\s+head=(FAIL|PASS)\s*$")


FIX_REPLAY_ANY = re.compile(r"(?i)^Fix-Replay:\s*(.*?)\s*$")


FIX_REPLAY_NONE = re.compile(r"(?i)^none\b\s*(?:—|–|--|-|:)\s*(.*)$")


FIX_REPLAY_NONE_MIN = 30  # characters of a `Fix-Replay: none — <why>` reason


FIX_REPLAY_VAGUE = re.compile(r"(?i)(?<![\w/])n/?a(?![\w/])|flak|can'?t|cannot")


def agentctl_revert_fix_replay(reason: str) -> str:
    """The `Fix-Replay: none — <why>` line agentctl's OWN revert of a culprit carries (blame's revert, the fixer's revert
    fallback; 2026-11-21 Main #2806-#2808: blame's revert carried none, FIX REPLAY refused it, main stayed red ~1 h). A
    revert puts main back to code that passed: there is no fix to replay, and the reason names the reverted change and
    the red, so the owner's weekly list reads it like any other."""
    return f"Fix-Replay: none — {reason}\n"


def red_replay_command(repo: str | None, d: dict[str, Any]) -> str | None:
    """The replay command for red data d (its run id in place of `{run}`), or None."""
    cmd = red_workflow_policy(repo, d.get("workflow"))["replay"]
    run = (d.get("last_run") or {}).get("databaseId")
    return cmd.replace("{run}", str(run)) if cmd and run else cmd


class _ReplayTrailers:
    """What the trailers of commits say of FIX REPLAY: the red names of `Fixes-Red:`, the claimed results (`Fix-Replay:
    <cmd> base=X head=Y`), the bare commands agentctl runs, the `none` reasons."""

    def __init__(self) -> None:
        self.named: set[str] = set()
        self.claimed: list[tuple[str, str, str]] = []
        self.bare: list[str] = []
        self.nones: list[str] = []

    def read(self, msg: str) -> None:
        for ln in commit_trailers(msg):  # the final block only: the one git reads, as the weekly list does
            self._line(ln)

    def _line(self, ln: str) -> None:
        k, _, v = ln.partition(":")
        if k.strip().lower() == "fixes-red":
            self.named |= trailer_values(v)
        claimed = FIX_REPLAY_TRAILER.match(ln)
        if claimed:
            self.claimed.append((claimed.group(1).strip(), claimed.group(2).upper(), claimed.group(3).upper()))
            return
        said = FIX_REPLAY_ANY.match(ln)
        if said and said.group(1):
            self._command_or_none(said.group(1))

    def _command_or_none(self, value: str) -> None:
        none = FIX_REPLAY_NONE.match(value)
        if none or value.lower() == "none":
            self.nones.append(none.group(1) if none else "")
        elif value not in self.bare:
            self.bare.append(value)


def fix_replay_trailers(repo: str, commits: list[str] | None) -> tuple[set[str], list[tuple[str, str, str]], list[str], list[str]]:
    """(the names Fixes-Red: gives, [(command, base, head)] of claimed results, [command] agentctl runs, [none
    reasons]) over commits' trailers."""
    found = _ReplayTrailers()
    for c in commits or []:
        found.read(commit_message(repo, c))
    return found.named, found.claimed, found.bare, found.nones


def fix_replay_none_lint(reason: str) -> str | None:
    """Why a `Fix-Replay: none` reason is no reason (too short, or vague), or None."""
    if len(reason or "") < FIX_REPLAY_NONE_MIN:
        return f"{len(reason or '')} characters, under {FIX_REPLAY_NONE_MIN}"
    m = FIX_REPLAY_VAGUE.search(reason)
    return f"it says {m.group(0)!r}: name what cannot replay and why" if m else None


def run_fix_replays(repo: str, base: str, head: str, commits: list[str] | None) -> list[dict[str, str]]:
    """AGENTCTL'S REPLAY (above): each bare `Fix-Replay: <command>` of a Fixes-Red push, run at base and at head, each in
    a throwaway detached worktree of repo: [{cmd, base, head, base_sha, head_sha}], a side PASS (exit 0), FAIL or
    TIMEOUT. Nothing to run (no Fixes-Red:, no bare command): []."""
    named, _claimed, bare, _nones = fix_replay_trailers(repo, commits)
    if not named or not bare:
        return []
    sweep_abandoned_replays(repo)
    out = []
    for cmd in bare:
        rec = {"cmd": cmd, "base_sha": base, "head_sha": head}
        for side, sha in (("base", base), ("head", head)):
            rec[side] = fix_replay_once(repo, sha, cmd, side)
        print_error(f"fix replay: `{cmd}` base={rec['base']} head={rec['head']}")
        out.append(rec)
    return out


OWNER_FILE = "owner.pid"


def abandoned_replay_trees(porcelain: str, logs: str, alive: Callable[[str], bool]) -> list[str]:
    """The replay worktrees (`<logs>/replay-<side>-X/tree`, from `git worktree list --porcelain`) whose run is gone: a
    SIGKILLed one runs no `finally` and leaves a 2-4 GB checkout. `alive(tmp)`: whether a live run owns the directory."""
    trees = [line[len("worktree "):] for line in porcelain.split("\n") if line.startswith("worktree ")]
    return [t for t in trees if os.path.basename(t) == "tree" and os.path.dirname(os.path.dirname(t)) == logs
            and os.path.basename(os.path.dirname(t)).startswith("replay-") and not alive(os.path.dirname(t))]


def replay_owner_alive(tmp: str) -> bool:
    """Whether the process named in `tmp`'s owner file lives (no file, no pid: it does not)."""
    pid = read_text_or(os.path.join(tmp, OWNER_FILE), "").strip()
    return pid.isdigit() and pid_alive(int(pid))


def remove_replay_dir(tmp: str) -> None:
    shutil.rmtree(tmp, ignore_errors=True)


def sweep_abandoned_replays(repo: str) -> None:
    """The worktrees and directories earlier replays left behind removed, then `git worktree prune`."""
    logs = os.path.realpath(state_root("fix-replay"))
    for tree in abandoned_replay_trees(git(repo, "worktree", "list", "--porcelain", check=False).stdout, logs,
                                       replay_owner_alive):
        git(repo, "worktree", "remove", "--force", tree, check=False)
        remove_replay_dir(os.path.dirname(tree))
    git(repo, "worktree", "prune", check=False)


def fix_replay_once(repo: str, sha: str, cmd: str, side: str) -> str:
    """`cmd` run (bash) in a throwaway detached worktree of repo at sha: PASS, FAIL or TIMEOUT; its log kept under the
    state root (fix-replay/<sha>-<command digest>-<side>.log: two replays of one push never share a log)."""
    import hashlib, tempfile
    logs = state_root("fix-replay")
    os.makedirs(logs, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=f"replay-{side}-", dir=logs)
    write_json(os.path.join(tmp, OWNER_FILE), os.getpid())
    wt = os.path.join(tmp, "tree")
    log = os.path.join(logs, f"{sha[:12]}-{hashlib.sha1(cmd.encode()).hexdigest()[:8]}-{side}.log")
    try:
        git(repo, "worktree", "add", "-q", "--detach", wt, sha)
        print_error(f"fix replay: `{cmd}` at {side} {sha[:10]} (log: {log})")
        with open(log, "w") as f:
            try:
                rc = process_runner().run(["bash", "-c", cmd], cwd=wt, stdin=subprocess.DEVNULL, stdout=f,
                                    stderr=subprocess.STDOUT, env=tool_env(),
                                    timeout=knob_fix_replay_timeout()).returncode
            except subprocess.TimeoutExpired:
                return "TIMEOUT"
        return "PASS" if rc == 0 else "FAIL"
    finally:
        git(repo, "worktree", "remove", "--force", wt, check=False)
        remove_replay_dir(tmp)
        git(repo, "worktree", "prune", check=False)
