# agentctl, part `redfixbetween`: the commit between a red run and a passing one that fixed the red: its Fixes-Red trailers, causes and files
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.statefile import read_record
from agentctl.core import git
from agentctl.trailers import trailer_format, trailer_values
from agentctl.paths import reds_dir
from agentctl.blameopen import PATHISH
from agentctl.runsigs import cause_of
from agentctl.textfiles import glob_paths


def run_workflows() -> dict[str, Any]:
    """{run number or id: workflow} of every run whose signatures are known."""
    out: dict[str, Any] = {}
    for p in glob_paths(reds_dir("runsig", "*.json")):
        rec = read_record(p)
        if rec:
            for n in (rec.get("run"), rec.get("number")):
                if n is not None:
                    out[str(n)] = rec.get("workflow")
    return out


def fix_between(repo: str | None, rec: dict[str, Any], red_head: str | None, green_head: str | None, causes: dict[str, Any],
                workflows: dict[str, Any]) -> tuple[str | None, bool]:
    """The commit between a red run's head and the next passing run's head that FIXED this red rather than it passing
    by chance (the owner, 2026-10-27: live drift #2051 was called a flake, and 03d646e63, `Fixes-Red: 2049`, which fixed
    the same failure in another workflow, had landed between): a `Fixes-Red:` naming one of its runs, a run with the
    same cause (any workflow) or a run of the same workflow, or a change to a file its failure names, or to CI's own
    workflows and actions -- a `Fixes-Red:` beside `Red-Unrelated:` names the red only to pass the gate, and fixes
    nothing (`landed_fix_commits`). (sha or None, known): known False when the commits between cannot be read here."""
    if not (repo and red_head and green_head):
        return None, False
    if red_head == green_head:
        return None, True
    chunks = _commits_between(repo, red_head, green_head)
    if chunks is None:
        return None, False
    named = _named_paths(rec)
    for chunk in chunks:
        sha, vals, files = _log_chunk(chunk)
        if _names_this_red(vals, rec, causes, workflows) or _touches_failure_or_ci(files, named):
            return sha, True
    return None, True


def _named_paths(rec: Any) -> set[str]:
    """The paths the red's failure line names."""
    return {m.group(1) for m in PATHISH.finditer(rec.get("line") or "")}


def _commits_between(repo: Any, red_head: Any, green_head: Any) -> Any:
    """The log of red_head..green_head as one chunk per commit (sha, trailers, files), or None when it cannot be read."""
    r = git(repo, "log", f"{red_head}..{green_head}", f"--format=%x00%H%x09{trailer_format(('Red-Unrelated', 'Fixes-Red'))}", "--name-only", check=False)
    return r.stdout.split("\0")[1:] if r.returncode == 0 else None


def _log_chunk(chunk: str) -> tuple[str, set[str], list[str]]:
    """One commit of fix_between's log: (sha, the Fixes-Red values it counts -- none beside Red-Unrelated --, files)."""
    head, _, files = chunk.partition("\n")
    sha, _, rest = head.partition("\t")
    unrelated, _, vals = rest.partition("\t")
    return sha, (set() if unrelated.strip() else trailer_values(vals)), files.split()


def _names_this_red(vals: set[str], rec: Any, causes: Any, workflows: Any) -> bool:
    """Do the Fixes-Red values name one of the red's runs, a run with its cause, or a run of its workflow?"""
    cause = cause_of(rec.get("job"), rec.get("line"))
    return bool(vals & set(map(str, rec.get("runs") or [])) or (cause and any(cause in causes.get(v, ()) for v in vals))
                or any(workflows.get(v) == rec.get("workflow") for v in vals))


def _touches_failure_or_ci(files: list[str], named: set[str]) -> bool:
    """Is one of the files CI's own workflows or actions, or one the failure names?"""
    return any(f.startswith((".github/workflows/", ".github/actions/")) or any(f.endswith(n) or n.endswith(f) for n in named)
               for f in files)
