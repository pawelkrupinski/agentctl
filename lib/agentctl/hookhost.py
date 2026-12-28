# agentctl, part `hookhost`: THE LEAF the Claude Code guards (claude-hooks/) reach the machine through: git, the disk, the directories
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
# An `adapter` row of quality/design-rules.tsv (files process env): the guards (rootcheckout, unboundedpoll) decide, this touches.

"""SystemHost: the real machine the guards ask -- rootcheckout.Host and unboundedpoll.ScriptFiles. Its working and
temporary directories and its environment are read once, when it is made (the guard's composition root,
claudehooks.run_guard); a git call never takes another agent's index lock and never inherits a repository from the hook's
own environment (GIT_DIR and friends)."""
from __future__ import annotations

import os
import subprocess
import tempfile
from typing import Dict, Tuple

GIT_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")
GIT_SECONDS = 20


class SystemHost:
    def __init__(self) -> None:
        self.env: Dict[str, str] = dict(os.environ)
        self.cwd = os.getcwd()
        self.tmp = tempfile.gettempdir()
        self.git_env = {**{k: v for k, v in self.env.items() if k not in GIT_VARIABLES}, "GIT_OPTIONAL_LOCKS": "0"}

    def git(self, cwd: str, *args: str) -> Tuple[int, str]:
        try:
            done = subprocess.run(["git", "-C", cwd, *args], env=self.git_env, capture_output=True, text=True,
                                  timeout=GIT_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            return 1, ""
        return done.returncode, done.stdout

    def is_dir(self, path: str) -> bool:
        return os.path.isdir(path)

    def is_file(self, path: str) -> bool:
        return os.path.isfile(path)

    def size(self, path: str) -> int:
        return os.path.getsize(path)

    def make_directories(self, path: str) -> None:
        os.makedirs(path, exist_ok=True)

    def write_text(self, path: str, text: str) -> None:
        with open(path, "w") as handle:
            handle.write(text)

    def read_text(self, path: str) -> str:
        with open(path, errors="replace") as handle:
            return handle.read()

    def remove(self, path: str) -> None:
        os.remove(path)
