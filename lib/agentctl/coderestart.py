# agentctl, part `coderestart`: the running code's restart: START_CODE, the git revision, the smoke check of committed code and the re-exec onto new code (restart_gate, restart_if_changed)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import subprocess
import sys
from typing import Any, Sequence
from agentctl.procrunner import ProcessRunner, process_runner
from agentctl.owned import Owned
import re
from agentctl.selfcode import TOOL_PATH, code_files, code_version
from agentctl.clock import wall_epoch
from agentctl.tickknobs import knob_restart_check
from agentctl.core import git, print_error, run_cmd
from agentctl.ports import InboxSink


START_CODE = code_version()


def code_rev(path: str = TOOL_PATH) -> str:
    """The git revision agentctl's code is, for people (the code hash names no commit: d1677f40 was 4d0fc92): ci-runner
    runs an export at /var/lib/agentctl-src/<rev> (agentctl-src's `git archive`, the directory named by the full rev);
    a checkout says its HEAD, `+dirty` when agentctl's code differs from it; '' when neither tells."""
    root = os.path.dirname(os.path.realpath(path))
    base = os.path.basename(root)
    if re.fullmatch(r"[0-9a-f]{40}", base):
        return base[:12]
    try:
        r = process_runner().run(["git", "-C", root, "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True,
                           timeout=10, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            return ""
        d = process_runner().run(["git", "-C", root, "status", "--porcelain", "--", os.path.basename(path), "lib/agentctl"],
                           capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        return r.stdout.strip() + ("+dirty" if d.stdout.strip() else "")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def start_rev(memo: dict[str, Any]):
    """code_rev() of the code this process started on (read once, at its first ask, into memo: Caches.code_restart)."""
    if "start_rev" not in memo:
        memo["start_rev"] = code_rev() if code_version() == START_CODE else ""
    return memo["start_rev"]


def smoke_check(path: str) -> tuple[bool, str]:
    """(ok, why): the code compiles (the entry and its package's parts) and `--selftest` (import, parser, fixture
    reads) passes, in a process of its own."""
    runner = process_runner()
    failure = _compile_failure(runner, path) or _selftest_failure(runner, path)
    return (False, failure) if failure else (True, "")


def _compile_failure(runner: ProcessRunner, path: str) -> str | None:
    """Why the entry and its package's parts do not compile (py_compile's last line), else None."""
    r = runner.run([sys.executable, "-m", "py_compile"] + [p for _r, p in code_files(path)], capture_output=True, text=True,
                   timeout=60)
    return failure_text("py_compile", r.returncode, r.stderr)


def _selftest_failure(runner: ProcessRunner, path: str) -> str | None:
    """Why `--selftest` does not pass (timed out, or its last line of output), else None."""
    try:
        r = runner.run([sys.executable, path, "--selftest"], capture_output=True, text=True, timeout=120,
                       stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "--selftest timed out"
    return failure_text("--selftest", r.returncode, r.stdout + r.stderr)


def failure_text(step: str, returncode: int, output: str) -> str | None:
    """`step: <the last line of its output>` (cut at 160) when the step exited non-zero, else None."""
    if not returncode:
        return None
    return f"{step}: " + (output.strip().splitlines() or ["failed"])[-1][:160]


def _file_holds(path: Any, data: Any) -> Any:
    """The file at path holds exactly data."""
    try:
        with open(path, "rb") as f:
            return f.read() == data
    except OSError:
        return False


def _smoke_committed(head: Any, shown: Any, smoked: dict[str, Any], *, inbox: InboxSink) -> None:
    """Smoke-check the committed code (shown: part -> bytes) in a tree of its own, once per commit: a failing commit is
    refused with one inbox entry naming it."""
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        _write_tree(t, shown)
        smoked[head] = smoke_check(os.path.join(t, "agentctl"))
    if not smoked[head][0]:
        line = f"CODE REFUSED: agentctl commit {head[:9]} fails its smoke check ({smoked[head][1]}); services keep running the old code"
        inbox.write("code", line, [line], [], 1)


def _write_tree(root: str, files: dict[str, bytes]) -> None:
    """The files (path below root -> bytes) written under root."""
    for rel, data in files.items():
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), "wb") as f:
            f.write(data)


def restart_gate(smoked: dict[str, Any], *, inbox: InboxSink):
    """(ok, why) for a re-exec onto the code on disk: only COMMITTED code (the file equals ~/bin's HEAD version) that
    passes the smoke check. A dirty working-tree edit is never picked up; a commit that fails the smoke check is refused
    once, with one inbox entry naming it (smoked: commit -> its smoke check, the process's restart memo's). Not a git
    checkout: allowed (nothing to judge by)."""
    d = os.path.dirname(TOOL_PATH)
    head = git(d, "rev-parse", "--verify", "-q", "HEAD", check=False)
    if head.returncode:
        return True, ""
    head = head.stdout.strip()
    shown = {}
    for rel, p in code_files(TOOL_PATH):  # every part, each equal to HEAD's: a dirty or untracked part is no code
        r = run_cmd(["git", "-C", d, "show", f"HEAD:{rel}"], text=False)
        if not (r.returncode == 0 and _file_holds(p, r.stdout)):
            return False, f"the working-tree {rel} is not ~/bin's HEAD {head[:9]} (uncommitted edit)"
        shown[rel] = r.stdout
    if head not in smoked:
        _smoke_committed(head, shown, smoked, inbox=inbox)
    ok, why = smoked[head]
    return ok, ("" if ok else f"commit {head[:9]} fails its smoke check ({why})")


def _note_restart_refused(why: Any, memo: dict[str, Any]) -> None:
    """Say once per reason why the new code is not picked up (memo["refused"]: the reason said last)."""
    if why and why != memo.get("refused"):
        memo["refused"] = why
        print_error(f"agentctl changed on disk but not restarted: {why}")


def restart_if_changed(memo: dict[str, Any], owned: Sequence[Owned] = (), argv: list[str] | None = None, *, inbox: InboxSink) -> None:
    """Re-exec this process on agentctl's new code (same pid; argv: given, else the first owner's, else this process's)
    once the file on disk changed. memo: the process's restart memo (Caches.code_restart: when the code was last
    checked, the refusal said last, each commit's smoke check).
    The owned locks are released with their records kept: the new process takes them back."""
    every = knob_restart_check()
    now = wall_epoch()  # the re-exec check is paced by the real clock: the code on disk changes in real time
    if not check_due(now, memo.get("checked_at", 0.0), every):
        return
    memo["checked_at"] = now
    now_code = code_version()
    if not code_changed(now_code):
        return
    ok, why = restart_gate(memo.setdefault("smoked", {}), inbox=inbox)
    if not ok:  # a dirty edit, or a commit that fails the smoke check: the old code keeps running
        _note_restart_refused(why, memo)
        return
    print_error(f"agentctl changed on disk ({START_CODE[:8]} -> {now_code[:8]}): restarting on the new code, pid {os.getpid()}")
    for o in owned:
        o.release(keep_record=True)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(sys.executable, [sys.executable, TOOL_PATH] + restart_argv(argv, owned))


def check_due(now: float, checked_at: float, every: float) -> bool:
    """Whether the code on disk is looked at again: `every` s since it was last (checked_at)."""
    return now - checked_at >= every


def code_changed(now_code: str) -> bool:
    """Whether the code on disk is code, and not the code this process started on."""
    return bool(now_code) and now_code != START_CODE


def restart_argv(argv: list[str] | None, owned: Sequence[Owned]) -> list[str]:
    """The arguments to re-exec with: those given, else the first owner's command (land's watch resumes as `agentctl
    watch`, not as `land`), else this process's."""
    if argv is not None:
        return list(argv)
    return list(owned[0].argv) if owned else sys.argv[1:]
