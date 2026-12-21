"""THE LIBRARY'S RELEASES, as the bump tool reads them: pure decisions over text the caller read (`git ls-remote --tags`,
`gh run list`). A release is a tag exactly `vX.Y.Z`; any other tag (`v1.2`, `v1.2.3-rc1`, `nightly`) is not one.

  release_commits(ls_remote) -> {tag: commit}   an annotated tag's peeled `^{}` row (the commit) wins over the tag object's row
  latest_release(commits) -> tag or None        the highest by semantic version (v0.10.0 beats v0.9.9)
  tag_of_commit(commits, commit) -> tag or None
  judge_ci(runs) -> (green|red|pending|missing, why)   the newest run of each workflow decides; no run at all is `missing`"""
from __future__ import annotations

import re
from typing import Dict, List, Mapping, Optional, Tuple

RELEASE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
LS_REMOTE_ROW = re.compile(r"^([0-9a-f]{40})\trefs/tags/(\S+?)(\^\{\})?$")


def release_commits(ls_remote: str) -> Dict[str, str]:
    peeled: Dict[str, str] = {}
    plain: Dict[str, str] = {}
    for line in ls_remote.splitlines():
        row = LS_REMOTE_ROW.match(line.strip())
        if row and RELEASE_TAG.match(row.group(2)):
            (peeled if row.group(3) else plain)[row.group(2)] = row.group(1)
    return {**plain, **peeled}


def version_of(tag: str) -> Tuple[int, int, int]:
    major, minor, patch = tag.removeprefix("v").split(".")
    return int(major), int(minor), int(patch)


def latest_release(commits: Mapping[str, str]) -> Optional[str]:
    return max(commits, key=version_of, default=None)


def tag_of_commit(commits: Mapping[str, str], commit: str) -> Optional[str]:
    return next((tag for tag, named in commits.items() if named == commit), None)


def judge_ci(runs: List[Dict[str, str]]) -> Tuple[str, str]:
    newest: Dict[str, Dict[str, str]] = {}
    for run in sorted(runs, key=lambda each: each.get("createdAt", "")):
        newest[run.get("workflowName", "")] = run
    if not newest:
        return "missing", "no CI run for the tag's commit"
    unfinished = sorted(name for name, run in newest.items() if run.get("status") != "completed")
    if unfinished:
        return "pending", f"not finished: {', '.join(unfinished)}"
    failed = [f"{name} ({run.get('conclusion')})" for name, run in sorted(newest.items()) if run.get("conclusion") != "success"]
    return ("red", f"not green: {', '.join(failed)}") if failed else ("green", f"{len(newest)} workflow(s) green")
