# agentctl, part `exceptionhistory`: the exception review's reads of the movies clone: main's new commits with their trailers and paths, a table's text at a commit, and movies' own ratchet diff of one commit
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# THE LEAF of the exception review (exceptionescapes.py decides, exceptionreview.py acts): every read is one bounded
# git or tool call that answers a value, None when it could not be read; nothing here decides. What counts as an escape
# and the ratchet rows come from movies' own tools, run in the clone, never a copy of their reading (2026-12-07, one
# source of truth): `scripts/design-rules/weekly_exceptions.py --commit <sha>... --json` (its registry of exception
# tables, trailers, skip rules) and `scripts/ratchet-diff <parent>..<sha> --tsv` (every baseline, its renames and marks).

import json
from typing import Any, Optional, Protocol

from agentctl.core import git, remote, run_cmd
from agentctl.trailers import trailer_format
from agentctl.exceptionescapes import REWORK_OF, LandedCommit, parse_log

SCAN_MAX = 300           # commits one scan reads at most (reverts.py's bound)
RATCHET_DIFF_TIMEOUT = 180  # s for one commit's ratchet diff (it reads the baselines at two refs: ~2 s)
ESCAPES_TIMEOUT = 300       # s for movies' escape reader over one batch (it reads the tables at two refs per commit)
ESCAPES_TOOL = "scripts/design-rules/weekly_exceptions.py"


class MoviesHistory(Protocol):
    """What the exception review reads (GitHistory below; the tests' fake holds commits in memory)."""

    def main(self) -> str: ...

    def contains(self, ancestor: str, descendant: str) -> bool: ...

    def commits(self, since: str, main: str) -> Optional[list[LandedCommit]]: ...

    def escapes(self, shas: list[str]) -> tuple[Optional[list[dict[str, Any]]], str]: ...

    def ratchet_rows(self, parent: str, sha: str) -> tuple[Optional[str], str]: ...


class GitHistory:
    """MoviesHistory over the movies clone `repo` (the server's own, or the laptop's)."""

    def __init__(self, repo: str) -> None:
        self.repo = repo

    def main(self) -> str:
        """The remote's main as this clone last fetched it, "" when unreadable."""
        r = git(self.repo, "rev-parse", "-q", "--verify", f"refs/remotes/{remote()}/main", check=False)
        return r.stdout.strip() if r.returncode == 0 else ""

    def contains(self, ancestor: str, descendant: str) -> bool:
        return git(self.repo, "merge-base", "--is-ancestor", ancestor, descendant, check=False).returncode == 0

    def commits(self, since: str, main: str) -> Optional[list[LandedCommit]]:
        """since..main, oldest first (at most SCAN_MAX, the newest), with their `Rework-Of:` values; None unreadable."""
        fmt = "%x1e%H%x1f%P%x1f%s%x1f" + trailer_format((REWORK_OF,), "%x1f", "%x1d") + "%x1f"
        r = git(self.repo, "log", "--no-merges", "--reverse", f"--max-count={SCAN_MAX}", f"--format={fmt}",
                f"{since}..{main}", check=False)
        return parse_log(r.stdout) if r.returncode == 0 else None

    def escapes(self, shas: list[str]) -> tuple[Optional[list[dict[str, Any]]], str]:
        """(movies' record of each commit -- its escapes, rows and skipped classes --, "") or (None, why it could not be read)."""
        argv = ["python3", "-I", ESCAPES_TOOL, "--json", *[x for sha in shas for x in ("--commit", sha)]]
        try:
            r = run_cmd(argv, timeout=ESCAPES_TIMEOUT, cwd=self.repo)
        except OSError as e:   # no clone, no python3
            return None, f"cannot run: {e}"
        if r.returncode != 0:
            return None, f"exit {r.returncode}: {r.stderr.strip()[-160:]}"
        try:
            records = json.loads(r.stdout)
        except ValueError as e:
            return None, f"unreadable output: {e}"
        return (records, "") if isinstance(records, list) else (None, "not a list")

    def ratchet_rows(self, parent: str, sha: str) -> tuple[Optional[str], str]:
        """(movies' ratchet diff of the commit as TSV, "") or (None, why it could not be read)."""
        r = run_cmd(["python3", "scripts/ratchet_diff_cli.py", f"{parent}..{sha}", "--tsv"], timeout=RATCHET_DIFF_TIMEOUT,
                    cwd=self.repo)
        return (r.stdout, "") if r.returncode == 0 else (None, f"ratchet-diff exit {r.returncode}: {r.stderr.strip()[-160:]}")
