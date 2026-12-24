# agentctl, part `upkeeppass`: the upkeep pass: the cleanup process, the finished fixers' trees, the test temp dirs, its log
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# 2026-12-24: the laptop's disk hygiene (caches, temp, the tools' cleaners, Docker images, the sbt caches) moved out to
# diskpruner (~/projects/diskpruner, its own LaunchAgent): this pass frees only what agentctl's own lifecycle leaves.

import os
import subprocess
import sys
from agentctl.ports import ItemStore
from agentctl.procrunner import process_runner
from agentctl.selfcode import TOOL_PATH
from agentctl.timefmt import iso_at
from agentctl.core import print_error
from agentctl.paths import state_root
from agentctl.testtmp import TEST_TMP_MAX_AGE, sweep_dead_prepush, sweep_test_temp
from agentctl.upkeepfixers import close_finished_fixer_trees


UPKEEP_CLEANUP_BOUND = 1800  # the cleanup process's hard bound (killed past it)


UPKEEP_CLEANUP_DEADLINE = 1200  # its own deadline: well before the bound, the removal reserve (300 s) included


def run_upkeep(store: ItemStore) -> list[str]:
    """One upkeep pass (see above); its lines, also appended to the state root's upkeep.log."""
    lines: list[str] = []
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
                f.write(f"{iso_at(store.clock())} {x}\n")
    except OSError as e:
        print_error(f"upkeep log not written ({str(e)[:160]})")
    return lines
