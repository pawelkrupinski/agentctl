# agentctl, part `blameprobe`: a culprit search's CI probe, started: its boundary, its tokens and the process that runs it
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
import os
import subprocess
import sys
from agentctl.selfcode import TOOL_PATH
from agentctl.clock import wall_epoch
from agentctl.core import spawn_detached
from agentctl.procs import process_start
from agentctl.paths import reds_dir
from agentctl.redrepos import red_repo_tag
from agentctl.blameopen import PATHISH, TEST_TOKEN


def blame_boundary(b: dict[str, Any], i: int) -> str:
    return b["base"] if i == 0 else b["groups"][i - 1]["end"]


# -- the probes: a detached `agentctl red probe` per boundary, its verdict in a JSON file
def blame_probe_start(repo: str, o_r: str, d: dict[str, Any], b: dict[str, Any], i: int) -> dict[str, Any]:
    num = (b.get("run") or {}).get("number")
    out = reds_dir(red_repo_tag(o_r, num), f"blame-{i}-{os.urandom(2).hex()}.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    argv = [sys.executable, TOOL_PATH, "red", "probe", "--kind", b["kind"], "--repo", repo, "--commit",
            blame_boundary(b, i), "--run", str(num), "--out", out, "--tokens", " ".join(blame_tokens(d))]
    with open(out[:-5] + ".log", "a") as logf:
        p = spawn_detached(argv, cwd=repo, stdin=subprocess.DEVNULL, stdout=logf, stderr=logf, start_new_session=True)
    return {"boundary": i, "commit": blame_boundary(b, i), "out": out, "pid": p.pid, "process_start": process_start(p.pid),
            "at": wall_epoch(), "kind": b["kind"]}


def blame_tokens(d: dict[str, Any]) -> list[str]:
    line = " ".join([str(d.get("line") or "")])
    return sorted(set(TEST_TOKEN.findall(line)) | {os.path.basename(p) for p in PATHISH.findall(line)})
