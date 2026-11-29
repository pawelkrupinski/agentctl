# agentctl, part `redcommits`: the unpushed commits of a worktree whose trailers name a red
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.core import git
from agentctl.allowedpaths import allowed_dir
from agentctl.trailers import trailer_format, trailer_values


def red_commits_naming(wt: str | None, names: Any, keys: tuple[str, ...] = ("Fixes-Red",)) -> list[tuple[str, float]]:
    """[(sha, commit time)] of the commits in worktree wt not on any remote whose trailers `keys` name one of names
    (runs, the key), the newest first."""
    if not allowed_dir(wt):
        return []
    fmt = f"%H%x09%ct%x09{trailer_format(keys)}"
    out = git(str(wt), "log", "HEAD", "--not", "--remotes", "-n", "200", f"--format={fmt}", check=False).stdout
    want = {str(n).lstrip("#") for n in names if n}
    got = []
    for line in out.splitlines():
        sha, ct, *vals = line.split("\t")
        if any(want & trailer_values(v) for v in vals) and ct.isdigit():
            got.append((sha, float(ct)))
    return got


def red_fixes_red_commits(wt: str | None, names: Any) -> str | None:
    """The first commit in worktree wt not on any remote whose `Fixes-Red:` names one of names (runs, the key), or None."""
    return next((sha for sha, _ct in red_commits_naming(wt, names)), None)
