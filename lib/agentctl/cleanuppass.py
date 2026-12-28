# agentctl, part `cleanuppass`: one `agentctl cleanup` pass: each repo's finished measure/* branches deleted on the forge
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# 2026-12-28: the merged worktrees and local branches this pass also removed are diskpruner's (~/projects/diskpruner, its
# `worktrees-*` rules, hourly). What needs the CI's runs to decide stays here.

import os
import sys
from typing import Any
from agentctl.ports import TimeSource
from agentctl.core import REPOS, dir_exists
from agentctl.paths import scratch
from agentctl.cleanupmeasure import sweep_measure_branches


def cmd_cleanup(a: Any, clock: TimeSource) -> int:
    """Every repo's finished measure branches deleted (listed when dry); 1 when one could not be read or deleted."""
    dry = only_lists(a, sys.stdin.isatty())
    print(f"{pass_title(dry)}; log: {os.path.join(scratch(), 'agentctl-deleted.log')}")
    return max([_swept(repo, dry, a.verbose, clock.time()) for repo in filter(dir_exists, repo_paths(a.repo or REPOS))], default=0)


def only_lists(a: Any, tty: bool) -> bool:
    """Whether the pass deletes nothing: --dry-run, or a person's terminal without --execute."""
    return a.dry_run or (tty and not a.execute)


def pass_title(dry: bool) -> str:
    return f"agentctl cleanup ({'DRY RUN' if dry else 'EXECUTE'})"


def repo_paths(repos: list[str]) -> list[str]:
    return [os.path.abspath(os.path.expanduser(r)) for r in repos]


def _swept(repo: str, dry: bool, verbose: bool, now: float) -> int:
    name = os.path.basename(repo)
    print(f"\n== {name}")
    return sweep_measure_branches(repo, name, dry, verbose, now)
