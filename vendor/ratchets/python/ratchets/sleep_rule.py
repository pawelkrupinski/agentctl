#!/usr/bin/env python3
"""THE ONE SLEEP RULE (the owner, 2026-12-02; run by the consumer's nosync check):
every JVM source that sleeps -- `Thread.sleep` called or passed, `TimeUnit.X.sleep(…)`, in ANY tree (main, test, it,
page, fixtures, testkit, Android, the build; counted by nosync_measure.py's `sleep-use`) -- has an EXCEPTION
ROW in the registry's `sleep-table`, in the design exemptions' format and lint (exemptions.py):

  sleep-use<TAB><file><TAB><added YYYY-MM-DD><TAB><role>: <why it sleeps><TAB><uses>

Production waits on the one injected sleep adapter (its own row), which the composition roots hand down, or on an event (a
scheduler's tick, a latch, a queue). A file sleeping with no row, or past its row, fails; a fall must lower its row (or
strike it) in the push making it; a row added or loosened lands only with `Design: <why>` in the commit's final trailer
block.

  sleep_rule.py --check [--range A..B]...   the tree against the rows (exit 1)

Exit 0; 1 on a violation; 2 on an error."""
from __future__ import annotations

import argparse
import os
import sys
from typing import Dict, List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
from ratchets import config, exemptions
from ratchets import nosync_measure as measure
from ratchets.seams import tool_files  # noqa: E402
from ratchets import tool_git, tool_process

KIND = measure.SLEEP_KIND
CONCURRENCY_KINDS = (measure.LOCK_KIND, measure.VOLATILE_KIND, measure.THREAD_KIND)
Measured = Dict[Tuple[str, str], float]


def measured(sources: Dict[str, str]) -> Measured:
    """Each sleeping file's uses, keyed as its row is: (`sleep-use`, path)."""
    return {(KIND, path): float(n) for path, text in sorted(sources.items()) if (n := measure.count_of(KIND, path, text))}


def sleep_table(path: str) -> exemptions.Table:
    """The sleep exceptions (the registry's `sleep-table`): every sleeping file has a row."""
    return exemptions.Table(
        path, trailers={"Design": (KIND,)},
        unlisted=(f"use(s) with no row in {path} -- take the injected sleep the composition root hands down, wait on an"
                  " event, or add a dated row saying why"))


def concurrency_table(path: str) -> exemptions.Table:
    """THE CONCURRENCY EXCEPTIONS (the registry's `concurrency-table`, none by default): a lock, a `@volatile` or a `new
    Thread` kept on purpose, a dated row with its specific why and its uses as its limit. The nosync ratchet holds each to
    its limit; this rule checks the rows themselves (date, specific why, trailer)."""
    return exemptions.Table(path, trailers={"Design": CONCURRENCY_KINDS},
                            standing="Locks, volatiles and hand-made threads kept as exceptions")


def problems(uses: Measured, ranges: List[str], files: tool_files.Files, registry: config.Config, repo: tool_git.GitRepo) -> List[str]:
    """Why the rows refuse the tree (exemptions.refusals, the one exception check): a sleeping file with no row, one past
    or below its row, a stale row, a row that is not a sleep's, a row's date or why, and a row added or loosened in
    `ranges` without `Design:`."""
    path = registry.setting("sleep-table")
    return exemptions.refusals(sleep_table(path), exemptions.text_of(files, path), uses, ranges, repo=repo)


def concurrency_problems(ranges: List[str], files: tool_files.Files, registry: config.Config, repo: tool_git.GitRepo) -> List[str]:
    """Why the concurrency exceptions' rows do not hold by themselves (their limits are the nosync ratchet's): a row's date or
    why, a row of another kind, a row added or loosened in `ranges` without `Design:`. None with no such table."""
    path = registry.setting("concurrency-table")
    if not path:
        return []
    return exemptions.refusals(concurrency_table(path), exemptions.text_of(files, path), {}, ranges, lambda _: False, repo)


def check(uses: Measured, ranges: List[str], files: tool_files.Files, registry: config.Config, repo: tool_git.GitRepo) -> bool:
    found = problems(uses, ranges, files, registry, repo) + concurrency_problems(ranges, files, registry, repo)
    table = registry.setting("sleep-table")
    if found:
        print(f"THE SLEEP RULE ({table}, and the concurrency table's rows) refuses:")
        print("\n".join(f"  - {p}" for p in found))
        return False
    print(f"sleep rule: every sleep has its row in {table} ({len(uses)} files)")
    return True


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="sleep-rule", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--range", action="append", default=[])
    args, _ = parser.parse_known_args(argv)  # the nosync report's own flags (--update, --out) pass through it
    files, git = tool_files.Files.here(), tool_git.Git.here()  # the composition root: the checkout it runs in
    try:
        registry = config.load(files, os.getcwd(), tool_process.environment())
        uses = measured({p: files.read_text(p) for p in git.lines("ls-files") if measure.holds(p)})
        return 0 if not args.check or check(uses, args.range, files, registry, tool_git.SubprocessGitRepo(git)) else 1
    except (OSError, ValueError, tool_git.Failed) as e:
        print(f"sleep-rule: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
