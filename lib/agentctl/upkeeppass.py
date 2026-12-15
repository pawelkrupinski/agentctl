# agentctl, part `upkeeppass`: the upkeep pass: the cleanup process, the finished fixers' trees, the test temp dirs, its log
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import subprocess
import sys
from agentctl.procrunner import process_runner
from agentctl.selfcode import TOOL_PATH
from agentctl.timefmt import ts
from agentctl.core import print_error
from agentctl.paths import state_root
from agentctl.fixerrecords import fixer_records
from agentctl.testtmp import TEST_TMP_MAX_AGE, sweep_dead_prepush, sweep_test_temp
from agentctl.redrecord import red_active
from agentctl.worktreeclose import close_worktree
from agentctl.clock import wall_epoch
from agentctl.govknobs import knob_sbt_cache_max_age_days, knob_sbt_cache_max_gb, knob_sbt_cache_path
from agentctl.sbtcacheprune import SbtCacheFiles, prune_line, prune_sbt_cache
from agentctl.sbtcachefiles import DiskSbtCacheFiles


def close_finished_fixer_trees(st):
    """Each ended fixer's worktree whose red is closed: closed when proven merged, clean and unused (close_worktree
    keeps it otherwise and says why). Returns the lines."""
    try:
        open_keys = {it["data"].get("key") for it in red_active(st).values()}
    except Exception:
        return []
    out = []
    for rec in fixer_records():
        wt = rec.get("worktree")
        if rec.get("alive") or not rec.get("ended") or rec.get("orphan") or not wt or not os.path.isdir(wt):
            continue
        if rec.get("key") in open_keys:
            continue
        out.append(close_worktree(wt))
    return out


def prune_sbt_cache_line(files: SbtCacheFiles | None = None, now: float | None = None) -> str:
    """The sbt build cache pruned to its bounds (govknobs: path, days, GB): the upkeep's line saying what it freed. The
    clock is read once here, the files are the real cache directory unless a test hands its own."""
    days, gb = knob_sbt_cache_max_age_days(), knob_sbt_cache_max_gb()
    held = files or DiskSbtCacheFiles(knob_sbt_cache_path())
    return prune_line(prune_sbt_cache(held, wall_epoch() if now is None else now, days, int(gb * 1e9)), days, gb)


UPKEEP_CLEANUP_BOUND = 1800  # the cleanup process's hard bound (killed past it)


UPKEEP_CLEANUP_DEADLINE = 1200  # its own deadline: well before the bound, the removal reserve (300 s) included


def run_upkeep(store, sbt_cache: SbtCacheFiles | None = None):
    """One upkeep pass (see above); its lines, also appended to the state root's upkeep.log."""
    lines = []
    try:  # its own process: cleanup prints, and the processor's stdout is never redirected under its other threads
        r = process_runner().run([sys.executable, TOOL_PATH, "cleanup", "--execute", "--no-remote", "--deadline",
                            f"{UPKEEP_CLEANUP_DEADLINE:g}"], capture_output=True, text=True, timeout=UPKEEP_CLEANUP_BOUND,
                           stdin=subprocess.DEVNULL)  # it stops by itself first: the bound never cuts a removal in half
        lines += [x.strip() for x in r.stdout.splitlines() if x.strip().startswith(("delete", "cleanup:"))]
        if r.returncode not in (0, 1):
            lines.append(f"cleanup exit {r.returncode}: {(r.stderr or r.stdout).strip()[-200:]}")
    except (OSError, subprocess.TimeoutExpired) as e:
        lines.append(f"cleanup failed: {str(e)[:200]}")
    lines += close_finished_fixer_trees(store)
    lines.append(prune_sbt_cache_line(sbt_cache))
    # the logs are maintain's to rotate, every 15 min (review 2026-11-26: this pass rotated them too)
    dead = sweep_dead_prepush(process_runner())
    if dead:
        lines.append(f"removed {dead} pre-push tree(s) whose hook is gone")
    n = sweep_test_temp()
    if n:
        lines.append(f"removed {n} test temp dir(s) older than {TEST_TMP_MAX_AGE // 60} min")
    try:
        os.makedirs(state_root(), exist_ok=True)
        with open(state_root("upkeep.log"), "a") as f:
            for x in lines:
                f.write(f"{ts()} {x}\n")
    except OSError as e:
        print_error(f"upkeep log not written ({str(e)[:160]})")
    return lines
