"""BUMP EVERY REPOSITORY THAT PINS THIS LIBRARY to one release, in one command (python3 -m ratchets.bump_cli; bin/ratchets-bump):

  bin/ratchets-bump [TAG] [--consumers FILE] [--repo NAME ...] [--owner TEXT] [--land] [--library-url URL]

TAG is a release tag `vX.Y.Z`; none means the LATEST release of the library's origin (the highest semantic version of its
`git ls-remote --tags`, a tag that is no release ignored; the chosen tag is printed). The consumers are the rows of a LOCAL table
(bump_table.py documents it; default ~/.config/ratchets/consumers.tsv): by default every row is bumped, `--repo` narrows it.

  1. the table's `root` directories are scanned for repositories pinning the library (a vendor/ratchets path, a VENDORED.tsv,
     a .gitmodules naming the library): one with no row, or a row the scan did not find, refuses everything (exit 2), so no
     consumer is silently left behind; a scan that finds nothing is refused alike;
  2. the tag must exist and the library's CI for its commit must be green (a red, missing or unfinished run refuses, exit 1;
     a CI that cannot be read is exit 2);
  3. per repository (two at once, each bounded): a worktree from origin/main, the pin moved, its parity steps (any
     difference stops that repository with the output), its checks, one commit; a repository already at the tag is skipped;
  3b. a row with an `owner` is refused unless the caller is that owner (`--owner`, else RATCHETS_BUMP_OWNER); and a repository is
     bumped by one run at a time: a lock per repository under ~/.cache/ratchets-bump/locks (bump_lock.py) refuses a second, naming
     the holder, and is taken over when its process is dead;
  3c. a release whose diff from the consumer's pin touches only paths of class `inert` in consumers/bump-classes.tsv (code no consumer
     gate runs: web page, release and bump tooling, the library's own tests and self-gate) skips that consumer's `parity` rows and
     says so; any `run` path, or a diff that cannot be read, keeps the full parity; a path in no class refuses that consumer (exit 2);
  4. only with --land are the commits landed, each by the repository's own `land` rows; without it the command prints each one.

Prints a summary table. Exit 0 all moved or already there, 1 a repository stopped or the tag was refused, 2 could not tell."""
from __future__ import annotations

import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, List, Mapping, Optional, Sequence, Tuple

from ratchets import bump_paths, bump_plan, bump_run, bump_table
from ratchets.bump_host import RunnerHost
from ratchets.bump_plan import EXIT_STOPPED, EXIT_UNREAD
from ratchets.bump_ports import Host
from ratchets.bump_run import Bump, Run
from ratchets.bump_table import Consumer, Table
from ratchets.release_tags import latest_release
from ratchets.seams.tool_files import Files
from ratchets.tool_process import SubprocessRunner, environment

LIBRARY_SLUG = "pawelkrupinski/ratchets"
DEFAULT_TABLE = "~/.config/ratchets/consumers.tsv"
RUNS = "~/.cache/ratchets-bump"
CLASSES = "consumers/bump-classes.tsv"  # beside bin/, in the library checkout that runs the bump
OWNER_ENV = "RATCHETS_BUMP_OWNER"
WORKERS = 2  # repositories bumped at once


def resolve_tag(requested: Optional[str], commits: Mapping[str, str]) -> Tuple[Optional[str], str]:
    """(tag, message): the requested release, else the highest one; None when there is none to use."""
    if requested is None:
        latest = latest_release(commits)
        return latest, f"latest release of {LIBRARY_SLUG}: {latest} ({commits[latest][:8]})" if latest else "no release tag"
    if requested in commits:
        return requested, f"release {requested} ({commits[requested][:8]})"
    return None, f"{requested} is not a release tag of {LIBRARY_SLUG}"


def pinning(host: Host, roots: Sequence[str]) -> List[str]:
    """The checkouts at or directly below a root whose origin/main pins the library (a worktree has a `.git` file, not a directory)."""
    candidates = sorted({path for root in roots for path in [root, *host.children(root)]})
    return [path for path in candidates if host.is_checkout(path) and bump_plan.listing_pins(
        host.listing(path), host.modules(path), LIBRARY_SLUG)]


def verify_coverage(host: Host, table: Table, say: Callable[[str], None]) -> None:
    """Say what pins the library; ValueError when the table and the scan disagree."""
    found = pinning(host, table.roots)
    say(f"ratchets-bump: repositories pinning the library: {', '.join(found) or 'none'}")
    problems = bump_plan.coverage_problems(found, sorted(consumer.repo for consumer in table.consumers))
    if problems:
        raise ValueError("; ".join(problems))


def judge_tag(host: Host, requested: Optional[str], url: str, say: Callable[[str], None]) -> Tuple[Optional[str], Mapping[str, str], str]:
    """(tag, commits, CI verdict): the tag None when it is no release; ValueError when the library cannot be read."""
    commits = bump_plan.tags_from(host.tags(url), url)
    tag, said = resolve_tag(requested, commits)
    say(f"ratchets-bump: {said}")
    if tag is None:
        return None, commits, "none"
    verdict, why = bump_plan.ci_from(host.ci_runs(LIBRARY_SLUG, commits[tag]), LIBRARY_SLUG, commits[tag])
    say(f"ratchets-bump: CI of {tag} ({commits[tag][:8]}): {verdict}, {why}")
    return tag, commits, verdict


def owner_refusal(consumer: Consumer, caller: str) -> Optional[str]:
    """Why the caller may not move this pin: its row names another owner. None when it names none or names the caller."""
    if not consumer.owner or consumer.owner == caller:
        return None
    return f"owned by {consumer.owner}, not {caller or 'an unnamed caller'} (--owner / {OWNER_ENV})"


def bump_all(host: Host, table: Table, requested: Optional[str], only: Sequence[str], land: bool, *, now: Callable[[], float],
             say: Callable[[str], None], library_url: str, runs_root: str, owner: str = "", classes: Sequence[bump_paths.Rule] = (),
             scratch_root: str = bump_run.SCRATCH_ROOT) -> int:
    """The whole command. `now` is read once, at the start: the run's folder name and every deadline."""
    started = now()
    try:
        verify_coverage(host, table, say)
        tag, commits, verdict = judge_tag(host, requested, library_url, say)
    except (ValueError, OSError) as error:
        say(f"ratchets-bump: could not tell: {error}")
        return EXIT_UNREAD
    if tag is None or verdict != "green":
        return EXIT_STOPPED
    chosen = [consumer for consumer in table.consumers if not only or consumer.name in only]

    def one(consumer: Consumer) -> bump_plan.Row:
        if consumer.owner:
            say(f"ratchets-bump: {consumer.name} is owned by {consumer.owner}")
        refused = owner_refusal(consumer, owner)
        if refused:
            return bump_plan.Row(consumer.name, "stopped", result=refused)
        run = Run(tag, dict(commits), f"{runs_root}/{tag}-{int(started)}/{consumer.name}",
                  f"{scratch_root}/{int(started)}-{table.consumers.index(consumer)}", library_url, started + consumer.timeout, land,
                  f"{runs_root}/locks", owner, tuple(classes))
        return Bump(host, consumer, run, now, say).go()

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        rows = list(pool.map(one, chosen))
    say("\n".join(bump_plan.table(rows)))
    return bump_plan.exit_code(rows)


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="ratchets-bump", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tag", nargs="?", metavar="TAG", help="a release tag vX.Y.Z; omitted: the latest release")
    ap.add_argument("--consumers", default=DEFAULT_TABLE, metavar="FILE", help=f"the consumer table (default {DEFAULT_TABLE})")
    ap.add_argument("--repo", action="append", default=[], metavar="NAME", help="only this consumer (repeatable)")
    ap.add_argument("--owner", default=None, metavar="TEXT", help=f"who is bumping (default ${OWNER_ENV}); a consumer whose row names another owner is refused")
    ap.add_argument("--land", action="store_true", help="land each commit through the consumer's own `land` rows")
    ap.add_argument("--library-url", default=f"https://github.com/{LIBRARY_SLUG}", help="where the library's tags and clone come from")
    return ap


def load_table(path: str, home: str, files: Files, only: Sequence[str]) -> Table:
    """The consumer table, its `--repo` names checked against it; ValueError or OSError when it cannot be used."""
    table = bump_table.parse_table(files.read_text(bump_table.expand(path, home)), home)
    unknown = sorted(set(only) - {consumer.name for consumer in table.consumers})
    if unknown:
        raise ValueError(f"no consumer named {', '.join(unknown)}")
    return table


def library_classes(files: Files) -> List[bump_paths.Rule]:
    """The class table of the library checkout running the bump; OSError or ValueError when it cannot be used."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return bump_paths.parse_rules(files.read_text(files.path(root, CLASSES)))


def main(argv: Sequence[str]) -> int:
    args = parser().parse_args(argv)
    env = environment()
    home, files = env.get("HOME", ""), Files.here()
    try:
        table = load_table(args.consumers, home, files, args.repo)
    except (OSError, ValueError) as error:
        print(f"ratchets-bump: could not use the consumer table {args.consumers}: {error}", file=sys.stderr)
        return EXIT_UNREAD
    try:
        classes = library_classes(files)
    except (OSError, ValueError) as error:
        print(f"ratchets-bump: could not use {CLASSES}: {error}", file=sys.stderr)
        return EXIT_UNREAD
    host = RunnerHost(SubprocessRunner(), files, env, os.getpid())
    return bump_all(host, table, args.tag, args.repo, args.land, now=time.time, say=lambda line: print(line, flush=True),
                    library_url=args.library_url, runs_root=bump_table.expand(RUNS, home),
                    owner=args.owner if args.owner is not None else env.get(OWNER_ENV, ""), classes=classes)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
