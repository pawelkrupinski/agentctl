"""THE LIBRARY'S RELEASES, as the bump tool reads them: pure decisions over text the caller read (`git ls-remote --tags`,
`gh run list`). A release is a tag exactly `vX.Y.Z`; any other tag (`v1.2`, `v1.2.3-rc1`, `nightly`) is not one.

  release_commits(ls_remote) -> {tag: commit}   an annotated tag's peeled `^{}` row (the commit) wins over the tag object's row
  latest_release(commits) -> tag or None        the highest by semantic version (v0.10.0 beats v0.9.9)
  tag_of_commit(commits, commit) -> tag or None
  judge_ci(runs) -> (green|red|pending|missing, why)   the newest run of each workflow on each ref decides, green on any ref is green; no run at all is `missing`"""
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


def newest_per_ref(runs: List[Dict[str, str]]) -> Dict[str, List[Dict[str, str]]]:
    """The newest run of each (workflow, ref), grouped by workflow."""
    newest: Dict[Tuple[str, str], Dict[str, str]] = {}
    for run in sorted(runs, key=lambda each: each.get("createdAt", "")):
        newest[(run.get("workflowName", ""), run.get("headBranch", ""))] = run
    by_workflow: Dict[str, List[Dict[str, str]]] = {}
    for (workflow, _), run in newest.items():
        by_workflow.setdefault(workflow, []).append(run)
    return by_workflow


def workflow_state(runs: List[Dict[str, str]]) -> str:
    """green when any ref's newest run succeeded, else pending when one is unfinished, else red."""
    if any(run.get("status") == "completed" and run.get("conclusion") == "success" for run in runs):
        return "green"
    return "pending" if any(run.get("status") != "completed" for run in runs) else "red"


def judge_ci(runs: List[Dict[str, str]]) -> Tuple[str, str]:
    """A workflow is judged by the newest run on each ref; the same commit passing on any ref is green (a tag run that
    flaked on infrastructure, e.g. a Maven 429, says nothing about the code a green main run already tested)."""
    by_workflow = newest_per_ref(runs)
    if not by_workflow:
        return "missing", "no CI run for the tag's commit"
    states = {workflow: workflow_state(each) for workflow, each in by_workflow.items()}
    unfinished = sorted(workflow for workflow, state in states.items() if state == "pending")
    if unfinished:
        return "pending", f"not finished: {', '.join(unfinished)}"
    failed = sorted(f"{workflow} ({by_workflow[workflow][-1].get('conclusion')})" for workflow, state in states.items() if state == "red")
    return ("red", f"not green: {', '.join(failed)}") if failed else ("green", f"{len(states)} workflow(s) green")
