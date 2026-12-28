# agentctl, part `upkeeppass`: the upkeep pass: the finished fixers' trees, the test temp dirs, its log
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# 2026-12-24: the laptop's disk hygiene (caches, temp, the tools' cleaners, Docker images, the sbt caches) moved out to
# diskpruner (~/projects/diskpruner, its own LaunchAgent): this pass frees only what agentctl's own lifecycle leaves.
# 2026-12-28: so did the merged worktrees and branches (its `worktrees-*` rules).

import os
from agentctl.ports import ItemStore
from agentctl.procrunner import process_runner
from agentctl.timefmt import iso_at
from agentctl.core import print_error
from agentctl.paths import state_root
from agentctl.testtmp import TEST_TMP_MAX_AGE, sweep_dead_prepush, sweep_test_temp
from agentctl.upkeepfixers import close_finished_fixer_trees


def run_upkeep(store: ItemStore) -> list[str]:
    """One upkeep pass (see above); its lines, also appended to the state root's upkeep.log."""
    lines = close_finished_fixer_trees(store)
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
