# agentctl, part `exceptionhistory`: the exception review's reads of the movies clone: main's new commits with their trailers and paths, a table's text at a commit, and movies' own ratchet diff of one commit
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# THE LEAF of the exception review (exceptionescapes.py decides, exceptionreview.py acts): every read is one bounded
# git or tool call that answers a value, None when it could not be read; nothing here decides. The ratchet rows come
# from movies' own tool (`scripts/ratchet-diff <parent>..<sha> --tsv`, run by its python entry in the clone), never a
# copy of its reading: it knows every baseline, its renames and its marks.

from typing import Optional, Protocol

from agentctl.core import git, remote, run_cmd
from agentctl.trailers import trailer_format
from agentctl.exceptionescapes import READ_TRAILERS, LandedCommit, parse_log

SCAN_MAX = 300           # commits one scan reads at most (reverts.py's bound)
RATCHET_DIFF_TIMEOUT = 180  # s for one commit's ratchet diff (it reads the baselines at two refs: ~2 s)


class MoviesHistory(Protocol):
    """What the exception review reads (GitHistory below; the tests' fake holds commits in memory)."""

    def main(self) -> str: ...

    def contains(self, ancestor: str, descendant: str) -> bool: ...

    def commits(self, since: str, main: str) -> Optional[list[LandedCommit]]: ...

    def text_at(self, ref: str, path: str) -> str: ...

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
        """since..main, oldest first (at most SCAN_MAX, the newest), with their trailers and paths; None unreadable."""
        fmt = "%x1e%H%x1f%P%x1f%s%x1f" + trailer_format(READ_TRAILERS, "%x1f", "%x1d") + "%x1f"
        r = git(self.repo, "log", "--no-merges", "--reverse", f"--max-count={SCAN_MAX}", "--name-only", f"--format={fmt}",
                f"{since}..{main}", check=False)
        return parse_log(r.stdout) if r.returncode == 0 else None

    def text_at(self, ref: str, path: str) -> str:
        """The file at ref ("" when it has none)."""
        r = git(self.repo, "show", f"{ref}:{path}", check=False)
        return r.stdout if r.returncode == 0 else ""

    def ratchet_rows(self, parent: str, sha: str) -> tuple[Optional[str], str]:
        """(movies' ratchet diff of the commit as TSV, "") or (None, why it could not be read)."""
        r = run_cmd(["python3", "scripts/ratchet_diff_cli.py", f"{parent}..{sha}", "--tsv"], timeout=RATCHET_DIFF_TIMEOUT,
                    cwd=self.repo)
        return (r.stdout, "") if r.returncode == 0 else (None, f"ratchet-diff exit {r.returncode}: {r.stderr.strip()[-160:]}")
