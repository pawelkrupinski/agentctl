"""THE BUMP'S HOST over the injected process runner and files: each method asks one thing and returns the answer, no decision."""
from __future__ import annotations

import shlex
from typing import List, Mapping, Optional, Sequence, Tuple

from ratchets.bump_paths import TREE_MARK, VERSION_FILE, VERSION_MARK
from ratchets.bump_ports import Reply
from ratchets.seams.tool_files import Files
from ratchets.tool_process import Captured, Command, Runner

SHORT, LONG = 60, 120  # seconds a read may take


def reply_of(done: Captured) -> Reply:
    return Reply(done.code, done.stdout, done.stderr)


class RunnerHost:
    """`env` is the process's environment, `pid` the process's own, both read once by the composition root."""

    def __init__(self, runner: Runner, files: Files, env: Mapping[str, str], pid: int) -> None:
        self.runner, self.files, self.env, self.pid = runner, files, env, pid

    def ask(self, argv: Sequence[str], cwd: Optional[str], seconds: float, env: Optional[Mapping[str, str]] = None,
            text: Optional[str] = None) -> Reply:
        return reply_of(self.runner.capture(Command(list(argv), env or self.env, cwd=cwd, timeout=seconds, input=text)))

    def tags(self, url: str) -> Reply:
        return self.ask(["git", "ls-remote", "--tags", url], None, LONG)

    def ci_runs(self, slug: str, commit: str) -> Reply:
        return self.ask(["gh", "run", "list", "-R", slug, "--commit", commit, "--limit", "50", "--json",
                         "status,conclusion,workflowName,headBranch,createdAt"], None, LONG)

    def listing(self, repo: str) -> Reply:
        return self.ask(["git", "-C", repo, "ls-tree", "-r", "--name-only", "origin/main"], None, LONG)

    def modules(self, repo: str) -> Reply:
        return self.ask(["git", "-C", repo, "show", "origin/main:.gitmodules"], None, SHORT)

    def script(self, script: str, cwd: str, seconds: float, scratch: str, text: Optional[str] = None) -> Reply:
        scratched = {**self.env, "TMPDIR": scratch, "JAVA_TOOL_OPTIONS": f"-Djava.io.tmpdir={scratch}"}
        return self.ask(["bash", "-c", f"set -euo pipefail\n{script}"], cwd, seconds, scratched, text)

    def library_changes(self, url: str, old: str, new: str, gitdir: str) -> Reply:
        """The library's tags fetched into a bare repository of this run, then the paths changed old..new, the mark, the tree of new."""
        git, quoted = f"git --git-dir={shlex.quote(gitdir)}", [shlex.quote(word) for word in (url, old, new)]
        script = (f"set -euo pipefail\ngit init --quiet --bare {shlex.quote(gitdir)}\n{git} fetch --quiet {quoted[0]} '+refs/tags/*:refs/tags/*'\n"
                  f"{git} diff --name-only {quoted[1]} {quoted[2]}\necho {TREE_MARK}\n{git} ls-tree -r --name-only {quoted[2]}\n"
                  f"echo {VERSION_MARK}\n{git} diff -U0 {quoted[1]} {quoted[2]} -- {VERSION_FILE}")
        return self.ask(["bash", "-c", script], None, LONG * 5)

    def git(self, arguments: Sequence[str], cwd: str, seconds: float, text: Optional[str] = None) -> Reply:
        return self.ask(["git", *arguments], cwd, seconds, None, text)

    def make_folder(self, path: str) -> Reply:
        return self.ask(["mkdir", "-p", path], None, SHORT)

    def children(self, directory: str) -> List[str]:
        return [self.files.path(directory, name) for name in self.files.list(directory)]

    def is_checkout(self, path: str) -> bool:
        return self.files.is_dir(self.files.path(path, ".git"))

    def identity(self) -> Tuple[int, str]:
        return self.pid, self.ask(["hostname"], None, SHORT).out.strip()

    def alive(self, pid: int) -> bool:
        return self.ask(["kill", "-0", str(pid)], None, SHORT).code == 0

    def claim(self, path: str) -> bool:
        self.files.make_directories(self.files.path(path, ".."))
        return self.files.claim_directory(path)

    def read_text(self, path: str) -> Optional[str]:
        return self.files.read_text(path) if self.files.exists(path) else None

    def write_text(self, path: str, text: str) -> None:
        self.files.write_text(path, text)

    def remove_tree(self, path: str) -> None:
        self.files.remove_tree(path)
