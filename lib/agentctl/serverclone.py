# agentctl, part `serverclone`: ci-runner's own clone: cloned into a temp dir and verified, kept healthy, repaired by a swap under its exclusive lock
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
import os
import re
import subprocess
import threading
from typing import Any
from agentctl.procrunner import process_runner
from agentctl.clock import Stopwatch, stopwatch
from agentctl.storeknobs import knob_clone_timeout, knob_movies_remote
from agentctl.govknobs import knob_clone_keepalive
from agentctl.core import git, pid_alive, remote
from agentctl.sdnotify import SD_READY, sd_notify
from agentctl.ids import stamp
from agentctl.knobread import environment_of


# THE SERVER CLONE IS ATOMIC (2026-10-29: the reconciler crash-looped at 11:33 mid-clone; the half clone's .git -- an
# incomplete object store, a stray shallow_* temp file -- passed for a clone, and every landing check's fetch of main
# failed for hours). A clone goes into a temp directory beside the target, is verified (origin/main resolves, its
# commits and its tree are all there) and only then renamed into place: a clone cut off anywhere leaves a temp
# directory (removed at the next start), never a target that looks complete.
CLONE_TMP = ".clone-tmp-"


def clone_temp_dirs(repo: str) -> list[tuple[str, int]]:
    """The temp clones beside repo: [(path, pid of their cloner)]."""
    parent, base = os.path.split(os.path.abspath(repo))
    out = []
    for p in glob.glob(os.path.join(parent, f".{base}{CLONE_TMP}*")):
        m = re.search(re.escape(CLONE_TMP) + r"(\d+)-", os.path.basename(p))
        out.append((p, int(m.group(1)) if m else 0))
    return out


def clean_clone_tmps(repo: str) -> list[str]:
    """Remove the temp clones an interrupted clone left (their cloner is gone). Returns what it removed."""
    import shutil
    gone = []
    for p, pid in clone_temp_dirs(repo):
        if pid and pid != os.getpid() and pid_alive(pid):
            continue
        shutil.rmtree(p, ignore_errors=True)
        gone.append(p)
    return gone


def clone_verify(path: str) -> tuple[bool, str]:
    """(ok, detail): the clone at path is usable: origin/main resolves, every commit behind it and its tip's tree are
    readable (the cheap connectivity check: commits, not every blob of history)."""
    for args in (("rev-parse", "--verify", "-q", f"{remote()}/main^{{commit}}"),
                 ("rev-list", "--quiet", f"{remote()}/main"),
                 ("rev-list", "--quiet", "--objects", "--no-walk", f"{remote()}/main")):
        r = git(path, *args, check=False)
        if r.returncode != 0:
            return False, f"git {' '.join(args)}: exit {r.returncode} {(r.stderr or '').strip()[-300:]}"
    return True, f"{remote()}/main resolves and is connected"


def clone_keepalive(what: str, started: Stopwatch):
    """One keepalive for a clone running since started (a Stopwatch)."""
    status = f"STATUS={what} ({int(started.elapsed())} s)"  # wall: waits on and times real processes and threads
    if SD_READY[0]:
        return sd_notify(f"WATCHDOG=1\n{status}")
    every = knob_clone_keepalive()
    return sd_notify(f"EXTEND_TIMEOUT_USEC={int(max(every * 4, 60) * 1_000_000)}\n{status}")


def run_clone(cmd: list[str], what: str) -> "subprocess.CompletedProcess[str]":
    """The clone, bounded by CLONE_TIMEOUT, with systemd keepalives meanwhile: CompletedProcess; raises
    subprocess.TimeoutExpired (the clone killed) past the bound."""
    bound = knob_clone_timeout()
    every = knob_clone_keepalive()
    started = stopwatch()
    got: dict[str, Any] = {}
    t = threading.Thread(target=_run_clone_process, args=(cmd, bound, got), name="clone", daemon=True)
    clone_keepalive(what, started)
    t.start()
    t.join(every)
    while t.is_alive():
        clone_keepalive(what, started)
        t.join(every)
    return clone_outcome(got)


def _run_clone_process(cmd: list[str], bound: float, got: dict[str, Any]) -> None:
    """The clone run bounded and waited for (subprocess.run), its answer or its failure left in `got`: the keepalives go
    on in the caller's thread meanwhile."""
    try:
        got["r"] = process_runner().run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=bound,
                                        env=dict(environment_of(), GIT_TERMINAL_PROMPT="0"))
    except (subprocess.TimeoutExpired, OSError) as x:
        got["x"] = x


def clone_outcome(got: dict[str, Any]) -> "subprocess.CompletedProcess[str]":
    """The finished clone's answer (`got`'s "r"), or its failure (its "x") raised."""
    if "x" in got:
        raise got["x"]
    return got["r"]


def clone_into_temp(repo: str, url: str, now: float) -> str:
    """A fresh, verified clone of url in a temp directory beside repo (never repo itself). Returns its path; raises
    SystemExit (the temp directory removed) when the clone or its verification fails."""
    import shutil
    parent, base = os.path.split(os.path.abspath(repo))
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, f".{base}{CLONE_TMP}{os.getpid()}-{stamp('event', now)}")
    try:
        _clone_and_verify(url, tmp)
    except SystemExit:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return tmp


def _clone_and_verify(url: str, tmp: str) -> None:
    """url cloned into tmp and verified; SystemExit says why when either fails (tmp left for the caller to remove)."""
    try:
        r = run_clone(["git", "clone", "--quiet", "--origin", remote(), url, tmp], f"cloning {url} into {tmp}")
    except subprocess.TimeoutExpired as x:
        raise SystemExit(f"agentctl tick: git clone {url} timed out after {x.timeout:.0f} s")
    require_cloned(url, r)
    ok, detail = clone_verify(tmp)
    require_verified(url, ok, detail)


def require_cloned(url: str, r: "subprocess.CompletedProcess[str]") -> None:
    """SystemExit naming git's stderr when the clone exited non-zero."""
    if r.returncode != 0:
        raise SystemExit(f"agentctl tick: git clone {url} failed: {r.stderr.strip()[:300]}")


def require_verified(url: str, ok: bool, detail: str) -> None:
    """SystemExit with clone_verify's detail when the fresh clone does not verify."""
    if not ok:
        raise SystemExit(f"agentctl tick: the fresh clone of {url} does not verify: {detail}")


def server_clone_remote(repo: str) -> None:
    """The clone's remote() must exist and point at $AGENTCTL_MOVIES_REMOTE: added (and fetched once) or re-pointed
    here (a clone made under another remote name keeps working without a re-clone)."""
    url = knob_movies_remote()
    if not url:
        return
    have = git(repo, "remote", "get-url", remote(), check=False)
    if have.returncode != 0:
        git(repo, "remote", "add", remote(), url)
        git(repo, "fetch", "--quiet", remote(), "main", check=False)
    elif have.stdout.strip() != url:
        git(repo, "remote", "set-url", remote(), url)


