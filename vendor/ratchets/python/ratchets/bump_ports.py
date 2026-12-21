"""WHAT THE BUMP ASKS OF THE WORLD (the repository's \"Side effects live at the leaves\" guideline): every decision of the bump takes a
`Host` and reads its `Reply`s; `bump_host.RunnerHost` is the one implementation that runs processes and reads directories, a test
hands in a runner that records instead. No method decides anything: it asks and returns the answer whole."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Protocol, Sequence, Tuple


@dataclass(frozen=True)
class Reply:
    """A command's answer: its exit code, stdout and stderr."""
    code: int
    out: str
    err: str = ""

    @property
    def text(self) -> str:
        return self.out + self.err


class Host(Protocol):
    def tags(self, url: str) -> Reply: ...  # `git ls-remote --tags URL`

    def ci_runs(self, slug: str, commit: str) -> Reply: ...  # gh's JSON of the CI runs of `commit` in the repository `slug`

    def listing(self, repo: str) -> Reply: ...  # the paths of the repository's origin/main

    def modules(self, repo: str) -> Reply: ...  # the .gitmodules of the repository's origin/main

    def script(self, script: str, cwd: str, seconds: float, scratch: str, text: Optional[str] = None) -> Reply: ...  # `bash -c` with TMPDIR in `scratch`

    def library_changes(self, url: str, old: str, new: str, gitdir: str) -> Reply: ...  # paths changed old..new, a mark line, new's tree paths

    def git(self, arguments: Sequence[str], cwd: str, seconds: float, text: Optional[str] = None) -> Reply: ...

    def make_folder(self, path: str) -> Reply: ...

    def children(self, directory: str) -> List[str]: ...  # the paths directly below a directory (OSError when there is none)

    def is_checkout(self, path: str) -> bool: ...  # a repository's own checkout: `.git` is a directory (a worktree's is a file)

    def identity(self) -> Tuple[int, str]: ...  # this process's (pid, host name)

    def alive(self, pid: int) -> bool: ...  # a process of this host with that pid exists (`kill -0`)

    def claim(self, path: str) -> bool: ...  # `path` made by this call alone (its parents made): False when it is taken

    def read_text(self, path: str) -> Optional[str]: ...  # the file's text, None when there is none

    def write_text(self, path: str, text: str) -> None: ...

    def remove_tree(self, path: str) -> None: ...  # a directory and all below it; none there is fine
