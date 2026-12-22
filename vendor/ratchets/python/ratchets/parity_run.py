"""PARITY, THE RUN (python3 -m ratchets.parity_run rows|verdicts|updates; the decisions are parity.py's). Run from the
consumer's checkout (a disposable one: `updates` copies it, `verdicts` judges ranges of its history):

  rows      --before DIR --after DIR [--expected expected-diff.tsv] [--ignore-scanned]
            the measured TSVs a consumer's code wrote into DIR and the library wrote into the other
  verdicts  --before CMD --after CMD [--branch REF] [--count N] [--fixtures FILE] [--min-ranges N] [--jobs N]
            [--expected expected-diff.tsv]
            each command run, with `{range}` replaced by `SHA^..SHA`, over the newest N first-parent commits of REF (default
            origin/main, 200) and over each fixture row (`name<TAB>range<TAB>refused|held`); `--jobs` calls at a time (default
            1), for a judge that measures the whole tree on every call. The judges run with $RATCHETS_MEASURE_CACHE set to a
            directory of this run (unless the caller set one): the library's measures keep each file's answer there, so the
            tree is measured once per side, not once per call (measure_cache.py). A release that changes the measure
            declares its row differences once (`rows --expected FILE`); the same FILE here accepts a verdict difference
            only when every differing line names a key a declared row covers, or is the frame (summary, header, advice) of a
            library gate whose differing rows all name one (an undeclared key, any other line naming none, or an exit
            change no such line explains stays red and is named)
  updates   --before CMD --after CMD --file BASELINE... [--expected expected-diff.tsv]
            each command run in its own copy of the checkout; the named baseline files must come out byte-identical and the
            commands exit alike. With the release's declared row differences (the same FILE as `rows`), a baseline may differ
            only in rows naming a declared key, and the exit only as a success beside a refusal of declared rows (its
            differing output declared keys and their gate's frame alone); anything else is named UNEXPLAINED

Exit 0 identical, 1 a difference (printed), 2 could not compare. A command is split into words, never run through a shell."""
from __future__ import annotations

import argparse
import os
import shlex
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Mapping, Optional, Sequence

from ratchets import measure_cache, parity, tool_git, tool_process
from ratchets.parity import Verdict
from ratchets.seams.tool_files import Files

DEFAULT_COUNT, DEFAULT_MIN_RANGES, DEFAULT_BRANCH = 200, 1, "origin/main"


class Judges:
    """Runs a consumer's judge or update command in a directory: the words of a template with `{range}` filled in."""

    def __init__(self, runner: tool_process.Runner, env: Mapping[str, str], cwd: str) -> None:
        self.runner, self.env, self.cwd = runner, env, cwd

    def verdict(self, template: str, rng: str) -> Verdict:
        done = self.runner.capture(self.command(template, rng, self.cwd))
        return Verdict.of(done.code, done.stdout, done.stderr)

    def command(self, template: str, rng: str, cwd: str) -> tool_process.Command:
        return tool_process.Command(shlex.split(template.replace("{range}", rng)), self.env, cwd=cwd)

    def update(self, template: str, cwd: str) -> int:
        """The update's exit code (kept for callers of the API; the run reads `updated`)."""
        return self.updated(template, cwd).code

    def updated(self, template: str, cwd: str) -> Verdict:
        """What the update did in `cwd`: its exit code and the lines it said."""
        done = self.runner.capture(self.command(template, "", cwd))
        return Verdict.of(done.code, done.stdout, done.stderr)


def read_tree(files: Files, directory: str) -> Dict[str, str]:
    """Every file below `directory` by its path from there."""
    return {os.path.relpath(path, files.path(directory)): files.read_text(path) for path in files.under(directory)}


def read_allowed(files: Files, path: Optional[str]) -> List[parity.Allowed]:
    return parity.parse_allowed(files.read_text(path)) if path else []


def report(problems: Sequence[str], measured: str) -> int:
    print("\n".join(problems) if problems else f"parity: identical ({measured})")
    return 1 if problems else 0


def rows(files: Files, before: str, after: str, expected: Optional[str], ignore_scanned: bool) -> int:
    mine, theirs = read_tree(files, before), read_tree(files, after)
    if not mine or not theirs:
        print(f"parity rows: {before if not mine else after} holds no measured file, so nothing was compared")
        return 2
    found = parity.row_differences(mine, theirs, ignore_scanned)
    refused, stale = parity.unexpected(found, read_allowed(files, expected))
    problems = [f"parity rows: {d}" for d in refused] + [
        f"parity rows: expected difference no longer occurs: {a.side} {a.file}: {a.line}" for a in stale]
    return report(problems, f"{len(mine)} files, {len(found)} expected differences")


def verdicts(judges: Judges, repo: tool_git.GitRepo, args: argparse.Namespace, fixtures: Sequence[parity.Fixture]) -> int:
    landed = parity.replay_names(args.count, [s for s in repo.commits(args.branch, first_parent=True) if repo.resolve(f"{s}^")])
    if len(landed) < args.min_ranges:
        print(f"parity verdicts: {args.branch} has {len(landed)} landed ranges, fewer than {args.min_ranges}")
        return 2
    named = {**landed, **{f.name: f.range for f in fixtures}}
    before = judged(judges, args.before, named, args.jobs)
    vacuous = vacuity(fixtures, before)
    if vacuous:
        print("\n".join(vacuous))
        return 2
    after = judged(judges, args.after, named, args.jobs)
    found = parity.mismatches(before, after)
    problems = parity.unexplained_mismatches(found, args.allowed)
    return report(problems, f"{len(landed)} ranges, {len(fixtures)} fixtures" + (f", {len(found)} explained differences" if found else ""))


def judged(judges: Judges, template: str, named: Mapping[str, str], jobs: int) -> Dict[str, Verdict]:
    """`template`'s verdict over every named range, `jobs` calls at a time (each call is a process of its own, sharing nothing
    with the others), by name in `named`'s order."""
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return dict(zip(named, pool.map(lambda rng: judges.verdict(template, rng), named.values())))


def positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"{text}: at least 1")
    return value


def vacuity(fixtures: Sequence[parity.Fixture], before: Mapping[str, Verdict]) -> List[str]:
    """Why the before verdicts prove nothing, if they do not: a fixture it does not answer as its row says, or no range judged."""
    out = parity.vacuous_fixtures(fixtures, before)
    if len(parity.unmeasured(before)) == len(before):
        out.append("parity verdicts: the before judge could not judge any range (exit 2)")
    return out


def updates(files: Files, judges: Judges, args: argparse.Namespace) -> int:
    with files.scratch("parity-before-") as one, files.scratch("parity-after-") as two:
        outcomes = []
        for template, copy in ((args.before, one), (args.after, two)):
            files.copy_tree(judges.cwd, copy)
            outcomes.append((judges.updated(template, copy), baseline_bytes(files, copy, args.file)))
        (before_said, before), (after_said, after) = outcomes
    exited = [f"parity updates: the update exited {before_said.code} (consumer) and {after_said.code} (library)"]
    if args.allowed is None:
        problems = parity.update_differences(before, after)
        return report((exited if before_said.code != after_said.code else []) + problems, f"{len(args.file)} baselines")
    keys = parity.declared_keys(args.allowed)
    code_left = parity.unexplained_update(parity.Mismatch("the update", before_said, after_said), keys)
    baselines_left = parity.unexplained_baselines(before, after, keys)
    problems = ([exited[0] + "".join(f"\n  UNEXPLAINED {u}" for u in code_left)] if code_left else []) + [
        f"parity updates: UNEXPLAINED {u}" for u in baselines_left]
    explained = len(parity.update_differences(before, after)) + int(before_said.code != after_said.code)
    return report(problems, f"{len(args.file)} baselines" + (f", {explained} explained differences" if explained else ""))


def baseline_bytes(files: Files, root: str, names: Sequence[str]) -> Dict[str, Optional[bytes]]:
    return {n: files.read_bytes(os.path.join(root, n)) if files.is_file(os.path.join(root, n)) else None for n in names}


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="ratchets.parity_run", description=(__doc__ or "").splitlines()[0])
    sub = top.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("rows")
    r.add_argument("--before", required=True)
    r.add_argument("--after", required=True)
    r.add_argument("--expected")
    r.add_argument("--ignore-scanned", action="store_true")
    for name in ("verdicts", "updates"):
        p = sub.add_parser(name)
        p.add_argument("--before", required=True)
        p.add_argument("--after", required=True)
    v = sub.choices["verdicts"]
    v.add_argument("--branch", default=DEFAULT_BRANCH)
    v.add_argument("--count", type=int, default=DEFAULT_COUNT)
    v.add_argument("--min-ranges", type=int, default=DEFAULT_MIN_RANGES)
    v.add_argument("--fixtures")
    v.add_argument("--expected")
    v.add_argument("--jobs", type=positive, default=1)
    sub.choices["updates"].add_argument("--file", action="append", required=True)
    sub.choices["updates"].add_argument("--expected")
    return top


def main(argv: Sequence[str]) -> int:
    args = parser().parse_args(argv)
    root = os.getcwd()
    files, env = Files.here(), tool_process.environment()
    runner = tool_process.SubprocessRunner()
    try:
        if args.mode == "rows":
            return rows(files, args.before, args.after, args.expected, args.ignore_scanned)
        if args.mode == "updates":
            args.allowed = read_allowed(files, args.expected) if args.expected else None  # read before either update runs
            return updates(files, Judges(runner, env, root), args)
        fixtures = parity.parse_fixtures(files.read_text(args.fixtures)) if args.fixtures else []
        args.allowed = read_allowed(files, args.expected)  # the declared row differences that explain a verdict difference
        with files.scratch("parity-measure-cache-") as kept:
            judging = {**env, measure_cache.ENVIRONMENT: env.get(measure_cache.ENVIRONMENT, kept)}
            return verdicts(Judges(runner, judging, root), tool_git.SubprocessGitRepo(tool_git.Git(runner, env, root)), args, fixtures)
    except (OSError, ValueError, tool_git.Failed) as e:
        print(f"parity {args.mode}: could not compare: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
