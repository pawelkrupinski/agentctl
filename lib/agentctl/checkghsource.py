# agentctl, part `checkghsource`: THE CHECK HISTORY'S GITHUB LEAF -- the check run source over `gh api` (the adapter: the network and `gh`'s process); checksync holds the port and the logic
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import re
import subprocess
from typing import Any, Callable, Optional
from agentctl.checkrecord import CheckRec
from agentctl.checksync import CHECK_PACE
from agentctl.forgeapi import ForgeHTTPError, api, forge_env
from agentctl.timefmt import iso_at

CHECK_PAGE = 100
COMMIT_GONE = re.compile(r"HTTP (404|422)\b")  # gh names the status in its stderr


class GhCheckRunSource:
    """The port over `gh api` (forgeapi: ETag-cached, counted in the github-calls tally)."""

    def __init__(self, pause: Callable[[float], Any]) -> None:
        self._pause = pause

    def runs(self, o_r: str, workflow: str, since: float) -> list[CheckRec]:
        out: list[CheckRec] = []
        for page in range(1, 40):
            got = (api(o_r, "GET", f"actions/workflows/{workflow}/runs",
                       {"per_page": CHECK_PAGE, "page": page, "status": "completed",
                        "created": ">=" + iso_at(since)[:10]}) or {}).get("workflow_runs") or []
            out += got
            if len(got) < CHECK_PAGE:
                break
            self._pause(CHECK_PACE)
        return out

    def jobs(self, o_r: str, run_id: int) -> list[CheckRec]:
        out: list[CheckRec] = []
        for page in range(1, 10):
            got = (api(o_r, "GET", f"actions/runs/{run_id}/jobs", {"filter": "all", "per_page": CHECK_PAGE, "page": page})
                   or {}).get("jobs") or []
            out += got
            if len(got) < CHECK_PAGE:
                break
        return out

    def job_log(self, o_r: str, job_id: int) -> Optional[str]:
        r = subprocess.run(["gh", "api", "--allow-escape-sequences", f"repos/{o_r}/actions/jobs/{job_id}/logs"],
                           capture_output=True, text=True, timeout=120, env=forge_env(o_r, kind="api GET jobs/N/logs"))
        return r.stdout if r.returncode == 0 else None

    def changed_paths(self, o_r: str, base: str, head: str) -> Optional[list[str]]:
        """The files that differ between two commits (GitHub's compare, at most its first 300); None when it cannot be read."""
        try:
            got = api(o_r, "GET", f"compare/{base}...{head}") or {}
        except Exception:  # a commit GitHub no longer has (a deleted check branch's): the diff is unknown, never guessed
            return None
        return [str(f.get("filename")) for f in got.get("files") or []]

    def commit_tree(self, o_r: str, sha: str) -> Optional[str]:
        """The tree sha of a commit; None when GitHub no longer has the commit (a deleted check branch's: 404, or 422 for an
        unknown sha). Any other refusal (a rate limit, a 5xx, a timeout) RAISES: the tree is not known YET, which is not gone
        (TreeLookup remembers a None as gone for good)."""
        try:
            got = api(o_r, "GET", f"git/commits/{sha}") or {}
        except ForgeHTTPError as e:
            if COMMIT_GONE.search(str(e)):
                return None
            raise
        return str((got.get("tree") or {}).get("sha") or "") or None
