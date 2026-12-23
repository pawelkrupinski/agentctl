# agentctl, part `clones`: the clones agentctl works in: a repository's main clone, fetching its main, a clone suspected corrupt and its healing switch.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import IO, Any, Generator
import re
import contextlib
import fcntl
import time
from agentctl.statefile import write_json
from agentctl.clock import stopwatch
from agentctl.storeknobs import knob_clone_lock_wait, knob_movies_remote
from agentctl.core import git, git_ok, remote
from agentctl.repos import server_repo
from agentctl.ports import CloneHold


def _clone_of_existing(path: Any) -> Any:
    """The main clone of a worktree that exists: its git common dir's checkout, else its own top level."""
    r = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False)
    if r.returncode == 0:
        common = os.path.realpath(r.stdout.strip())
        clone = os.path.dirname(common) if os.path.basename(common) == ".git" else common
        if os.path.isdir(clone):
            return clone
    return git(path, "rev-parse", "--show-toplevel").strip()


def main_clone(path: str) -> Any:
    """The main clone a worktree belongs to (its git common dir's checkout): what a DETACHED process works from, since
    the worktree it was started for may be removed under it (2026-10-27: a watch crashed with `git rev-parse
    --show-toplevel in ~/projects/movies-wt-gate-closed: cannot change to ...` after its agent removed the worktree at
    LANDED). A path that is gone resolves by name: <clone>-wt-<name> -> <clone> (or ~/projects/<clone> for a tree that was on the volume)."""
    if path and os.path.isdir(path):
        return _clone_of_existing(path)
    m = re.match(r"^(.*?)-wt-[^/]+/?$", path or "")
    if m:
        # a gone lane tree on the volume (<projects>/wt/<clone>-wt-<name>, or its real path) names its clone beside `wt`
        for clone in (m.group(1), os.path.join(os.path.expanduser("~"), "projects", os.path.basename(m.group(1)))):
            if os.path.isdir(clone):
                return clone
    raise RuntimeError(f"{path}: gone, and no main clone found for it")


# THE CLONE HEALS ITSELF (2026-10-29: `git fetch --refetch` could not repair the half clone either: "shallow roots
# are not allowed to be updated"). A fetch of main failing with a corruption signature marks the clone suspect; the
# processor's "clone health" step re-probes it (clone_health: verified, and a fetch of main works) and, when it is
# broken, clones afresh into a temp directory and swaps it in under the clone lock (exclusive: every step and checker
# that uses the clone holds it shared). The broken copy is kept as <repo>.broken-<ts> (the newest one only, older ones
# deleted after a successful swap); the check and waiting worktrees are re-linked to the new clone. A CLONE condition
# says so, and the same probe, passing, closes it. Only the server's own clone ($AGENTCTL_MOVIES_REMOTE set): never a
# person's checkout.
CORRUPT_GIT = re.compile(r"did not send all necessary objects|Could not read [0-9a-f]{7,}|missing (blob|tree|commit|tag) "
                         r"object|is missing|failed to traverse parents|shallow roots are not allowed|bad object|"
                         r"bad tree object|unable to read [0-9a-f]{7,}|is corrupt|object file .* is empty|"
                         r"inflate: data stream error|invalid object|unable to parse object", re.I)


def heal_enabled(repo: str) -> bool:
    return bool(knob_movies_remote()) and \
        os.path.realpath(repo) == os.path.realpath(server_repo())


def clone_side(repo: str, what: str) -> str:
    parent, base = os.path.split(os.path.abspath(repo))
    return os.path.join(parent, f".{base}.{what}")


def suspect_record(heals: bool, error: str) -> dict[str, str] | None:
    """The record that marks a clone suspect: a git `error` that looks like corruption (CORRUPT_GIT) on a clone that heals
    (`heals`, heal_enabled); None otherwise."""
    if heals and CORRUPT_GIT.search(error or ""):
        return {"error": (error or "").strip()[-2000:]}
    return None


def note_clone_suspect(repo: str, error: str) -> Any:
    """A git error on the clone that looks like corruption: the clone health step looks at it next tick."""
    record = suspect_record(heal_enabled(repo), error)
    if record:
        write_json(clone_side(repo, "suspect.json"), record)
    return record is not None


# A head of main a clone lacks is fetched at most once per this many seconds (red_main_current, MainContainment).
RED_MAIN_REFETCH = 300


def fetch_main(repo: str) -> Any:
    """git fetch <the forge remote> main in repo: (ok, git's stderr). A corruption signature marks the clone suspect."""
    forge = remote()
    r = git(repo, "fetch", "--quiet", forge, "main", check=False)
    out = (r.stderr or "").strip()
    resolves = git_ok(repo, "rev-parse", "--verify", "-q", f"{forge}/main")
    if r.returncode == 0 and resolves:
        return True, out
    out = out or fetch_failure(r.returncode, forge)
    note_clone_suspect(repo, out)
    return False, out


def fetch_failure(returncode: int, remote_name: str) -> str:
    """What to say of a fetch of main that failed with no stderr: its exit code, or that `<remote>/main` does not resolve
    after an exit 0."""
    return f"exit {returncode}" + ("" if returncode else f"; {remote_name}/main does not resolve")


@contextlib.contextmanager
def clone_gated(repo: str) -> Generator[tuple[IO[str], IO[str]], None, None]:
    """The clone's two lock files, open, the gate taken exclusive (its holder releases it: fcntl.LOCK_UN): (gate, lock)."""
    os.makedirs(os.path.dirname(clone_side(repo, "x")), exist_ok=True)
    with open(clone_side(repo, "clone-gate.lock"), "a+") as gate, open(clone_side(repo, "clone.lock"), "a+") as lk:
        fcntl.flock(gate, fcntl.LOCK_EX)
        yield gate, lk


@contextlib.contextmanager
def clone_exclusive(repo: str, wait: float | None = None) -> Generator[bool, None, None]:
    """The swap's hold: the gate (no new user), then the lock once every user let go. Yields False after wait s."""
    wait = knob_clone_lock_wait() if wait is None else wait
    with clone_gated(repo) as (gate, lk):
        try:
            deadline = stopwatch(wait)
            while True:
                try:
                    fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if deadline.expired():
                        yield False
                        return
                    time.sleep(0.2)  # wall: waits on and times real processes and threads
            try:
                yield True
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)
        finally:
            fcntl.flock(gate, fcntl.LOCK_UN)


@contextlib.contextmanager
def clone_shared(repo: str, holding: CloneHold = CloneHold.NOT_HELD) -> Generator[CloneHold, None, None]:
    """Use the clone: shared under its lock (the swap takes it exclusive), yielding HELD for the frames below to pass on.
    A no-op where it never heals, and where the caller passes holding=HELD (its own hold, nested)."""
    if holding is CloneHold.HELD or not heal_enabled(repo):
        yield CloneHold.HELD
        return
    with clone_gated(repo) as (gate, lk):  # a swap waiting for the lock holds the gate: no new user starves it
        try:
            fcntl.flock(lk, fcntl.LOCK_SH)
        finally:
            fcntl.flock(gate, fcntl.LOCK_UN)
        try:
            yield CloneHold.HELD
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)
