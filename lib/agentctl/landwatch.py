# agentctl, part `landwatch`: land's watch.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.ports import FlowDecision, Item, ItemStore, RunsReader
from agentctl.clock import epoch_now
from agentctl.core import print_error
from agentctl.repos import movies_repo_path, red_repo_clone, slug
from agentctl.clones import main_clone
from agentctl.landwatchlook import watch_look


# ---------------------------------------------------------------- land: the watch after LANDED
# The owner (2026-10-26): "whenever an agent pushed to main, make a script watch the corresponding convergence and main
# build and tell the agent if it fails". With no pre-merge CI, main's CI is where a change is tested in full: land keeps
# running after LANDED until Main and the convergence say green or red, so the agent (land in the background) hears it.
# Every kind but `main` is a dispatched suite (pick_convergence_run): the convergence, kicked by Main, and Identity takes
# (the takes rows split out of it, 2026-11-08), dispatched by the convergence's preflight.
WATCH = {"pawelkrupinski/movies": {"main": ("Main", "main.yml"),
                                   "convergence": ("Identity model convergence", "identity-model-convergence.yml"),
                                   "takes": ("Identity takes", "identity-takes.yml")}}


def failed_jobs(o_r: str, rid: int | str, runs: RunsReader):
    return [j["name"] for j in runs.run_jobs(o_r, rid) if j.get("conclusion") in ("failure", "timed_out", "cancelled")]


def start_watch(st: ItemStore, repo: str, sha: str, pushed_at: float | None, worktree: str | None = None, close: str | None = None, session: str | None = None, o_r: str | None = None, follower: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The landed sha's watch item: created once, a second start leaves it as it is (the sha's ONE watch, whichever
    host or follower starts it). follower: {followed_by, followed_until}, a `land --follow` that watches it itself
    (claim_watch)."""
    o_r = o_r or slug(repo)
    if not WATCH.get(o_r):
        return None
    return st.put_item("watch", sha, "watching", {"repo": main_clone(repo), "o_r": o_r, "pushed_at": pushed_at or epoch_now(),
                                                       "worktree": worktree or repo, "close": close, "session": session,
                                                       "next_at": 0, **(follower or {})})


def watch_clone(dd: dict[str, Any]):
    """THIS host's clone of a watch item's repo. The item names its repo by o_r, its GitHub slug -- the same on every
    host -- and `repo`, the clone path of the host that made it, is used only where it is that repo here (review round
    7: a laptop follower's item, taken over by ci-runner's tick, named /Users/... there: every look failed, and the
    watch ended UNKNOWN at its deadline)."""
    o_r, p = dd["o_r"], dd.get("repo")
    if p and os.path.isdir(p):
        try:
            if slug(p) == o_r:
                return p
        except (Exception, SystemExit) as e:
            print_error(f"land watch: no slug for {p} ({str(e)[:160]}); looking for the clone")
    c = red_repo_clone(o_r)
    if c:
        return c
    raise RuntimeError(f"no clone of {o_r} on {os.uname().nodename} (red-repos.json `clone`, {movies_repo_path()})")


def watch_event(it: Item, verdict: str, severity: str = "info", code: int = 0):
    dd = it["data"]
    return {"text": verdict.splitlines()[0], "severity": severity,
            "audience": {"worktree": dd.get("worktree"), "session": dd.get("session")},
            "refs": {"verdict": verdict.splitlines()[0], "tail": verdict.splitlines()[1:25], "exit": code,
                     "command": "watch", "sha": it["id"], "close": dd.get("close")}}


def watch_outcome(it: Item) -> str:
    """A watch item's verdict: its state, or -- an `unknown` item a follower re-watched (WatchClaim) -- that
    follower's `outcome`, kept on the item (a terminal state is never left)."""
    return (it.get("data") or {}).get("outcome") or it["state"]


def _watch_red_lines(o_r: Any, sha: Any, flows: Any, reds: Any, *, runs: Any) -> Any:
    lines = []
    for kind, r in reds:
        try:
            failed = failed_jobs(o_r, r["databaseId"], runs)
        except (Exception, SystemExit) as e:  # the verdict stands without the job names
            print_error(f"could not read the jobs of run {r['databaseId']} ({str(e)[:120]})")
            failed = []
        lines.append(f"WATCH RED: {flows[kind][0]} #{r.get('number')} {', '.join(failed) or r.get('conclusion')} "
                     f"(it contains your {sha[:10]}: if your change broke it, fix forward now with `Fixes-Red: "
                     f"{r.get('number')}`)")
    return "\n".join(lines)


def watch_verdict(o_r: str, sha: str, flows: dict[str, tuple[str, str]], done: dict[str, FlowDecision], *, runs: RunsReader) -> tuple[str, str, list[tuple[str, int | None]]] | None:
    """('red', lines, [(workflow, number)]) when a decided run is red, ('ok', line, []) when every flow is decided
    green (or the convergence never started), else None."""
    reds = [(k, r) for k, (r, ok) in done.items() if r is not None and ok is False]
    if reds:
        return "red", _watch_red_lines(o_r, sha, flows, reds, runs=runs), [(flows[k][0], r.get("number")) for k, r in reds]
    if len(done) == len(flows):
        parts = [f"{flows[k][0].split()[0] if k == 'main' else k} " +
                 (f"#{r.get('number')} green" if r else "none started") for k, (r, _ok) in done.items()]
        return "ok", "WATCH OK: " + ", ".join(sorted(parts, key=lambda x: not x.startswith("Main"))), []
    return None


def watch_eval(repo: str, sha: str, pushed_at: float, o_r: str, flows: dict[str, tuple[str, str]], now_: float, *, runs: RunsReader) -> tuple[str, str, list[tuple[str, int | None]]] | None:
    """The tick's look at a watch item: ('ok', line, []), ('red', lines, reds) or None (undecided)."""
    done = {}
    watch_look(repo, sha, o_r, flows, done, pushed_at, pushed_at, now_, runs=runs)
    v = watch_verdict(o_r, sha, flows, done, runs=runs)
    return (v[0], v[1] + f" ({sha[:10]})", v[2]) if v and v[0] == "ok" else v
