"""THE GATE'S BASE: the commit CI judges a push from (its ratchets judge BASE..AFTER), printed on stdout.

    python3 -m ratchets.gate_base [--workflow FILE] --after SHA --branch NAME [--since SHA]

--workflow is the gating workflow's file name under .github/workflows; by default the registry's `gate-workflow`
setting (ratchets.tsv). The main branch and the ref a branch forks from are the `main-branch` / `main-ref` settings.

WHY. CI used to judge github.event.before..github.sha. Two quick pushes broke that: concurrency's cancel-in-progress
(and GitHub's one-pending-run-per-group rule, which cancels a queued run even without it) cancels the first push's run,
and the second run judges only its own commits, so the first push's commits never had their trailers checked
(RV-SMALL, 2026-11-23). An all-zero `before` (a new branch, a force push) judged an empty range on main. So the base is
not the previous push but the last commit THE GATE PASSED:

  1. --since SHA (workflow_dispatch input `since`, the recovery after a force push dropped every passed commit): it,
     when it is an ancestor of AFTER;
  2. the newest SUCCESSFUL run of the gating workflow on this branch (the GitHub API, newest first) whose head commit is an
     ancestor of AFTER and not AFTER itself; a run's success means everything up to its head passed. On a branch other
     than main, merge-base(origin/main, AFTER) instead when that passed head does not contain it: the branch took main in
     after its last pass, and from the passed head the range would judge main's own commits a second time (a weekly
     update branch refused two of main's commits that way, 2026-12-29);
  3. on a branch other than main with no such run: merge-base(origin/main, AFTER), the branch's own commits;
  4. otherwise (main, and no passed ancestor: a force push past every passed commit, or the first run) no base: exit 2,
     loudly. An empty range on main would judge nothing.

EXIT. 0 the base printed; 2 could not decide (no passed ancestor on main, the API unreadable, a bad argument).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
from typing import Callable, Iterable, List, Mapping, Optional

from ratchets import config, tool_git, tool_http, tool_process
from ratchets.seams.tool_files import Files

RUNS_PER_PAGE = 100  # the newest passed runs looked at; a passed ancestor further back than this fails loudly
API_TIMEOUT = 30.0   # seconds


class NoBase(Exception):
    """The gate cannot say which commit to judge from; the message says why and what to do."""


def resolved(rev: str, repo: tool_git.GitRepo) -> str:
    sha = repo.resolve(rev)
    if sha is None:
        raise NoBase(f"{rev} is not a commit in this checkout (fetch-depth 0 needed)")
    return sha


def gate_base(after: str, branch: str, repo: tool_git.GitRepo, passed_heads: Callable[[], Iterable[str]],
              since: Optional[str] = None, workflow: str = "the gating workflow", main: str = "main",
              main_ref: str = "origin/main") -> str:
    """The commit to judge AFTER from (the module's numbered rules). `passed_heads` yields the head commits of the
    gating workflow's successful runs on `branch`, newest first; it is asked only when `since` is not given. A commit
    this checkout lacks (force-pushed away) is no ancestor."""
    after = resolved(after, repo)
    if since:
        since = resolved(since, repo)
        if not repo.is_ancestor(since, after):
            raise NoBase(f"--since {since} is not an ancestor of {after}")
        return since
    for head in passed_heads():
        if head != after and repo.is_ancestor(head, after):
            return _later_fork_point(head, after, branch, repo, main, main_ref)
    if branch != main:
        return _fork_point(after, repo, main_ref)
    raise NoBase(
        f"no passed run of {workflow} on {main} is an ancestor of {after} (a force push past every passed commit, or"
        f" the first run): judging nothing would pass anything. Dispatch the workflow with `since` set to the last"
        f" commit you know passed."
    )


def _fork_point(after: str, repo: tool_git.GitRepo, main_ref: str) -> str:
    merge_base = repo.merge_base(main_ref, after)
    if merge_base is None:
        raise NoBase(f"no merge-base of {main_ref} and {after}")
    return merge_base


def _later_fork_point(passed: str, after: str, branch: str, repo: tool_git.GitRepo, main: str, main_ref: str) -> str:
    """On a branch, the fork point when the passed head does not contain it: the branch took main in after its last
    pass, and from the passed head the range would hold main's own commits, which main's gate judged (rule 2's
    exception). The branch's own commits since the fork point are judged again, so the range only widens on them."""
    if branch == main:
        return passed
    merge_base = repo.merge_base(main_ref, after)
    return merge_base if merge_base is not None and not repo.is_ancestor(merge_base, passed) else passed


def runs_url(api: str, repository: str, workflow: str, branch: str) -> str:
    return (f"{api}/repos/{repository}/actions/workflows/{urllib.parse.quote(workflow)}/runs"
            f"?branch={urllib.parse.quote(branch)}&status=success&per_page={RUNS_PER_PAGE}")


def head_commits(body: object, workflow: str, branch: str) -> List[str]:
    """The head commits of the runs the API answered with (NoBase when the answer is not a runs list or a run has none)."""
    runs = body.get("workflow_runs") if isinstance(body, dict) else None
    if not isinstance(runs, list):
        raise NoBase(f"the runs API answered without a workflow_runs list: {str(body)[:200]}")
    heads = [run.get("head_sha") if isinstance(run, dict) else None for run in runs]
    if not all(isinstance(head, str) and head for head in heads):
        raise NoBase(f"a run of {workflow} on {branch} came back without a head_sha")
    return heads  # type: ignore[return-value]  # every one a non-empty str, checked above


def github_passed_heads(http: tool_http.Http, repository: str, workflow: str, branch: str, token: str,
                        api: str = "https://api.github.com") -> List[str]:
    """Head commits of the successful runs of `workflow` on `branch`, newest first (one page of RUNS_PER_PAGE)."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    try:
        body = json.loads(http.get(runs_url(api, repository, workflow, branch), headers, API_TIMEOUT))
    except (tool_http.HttpError, ValueError) as error:
        raise NoBase(f"could not read the passed runs of {workflow} on {branch}: {error}") from error
    heads = head_commits(body, workflow, branch)
    print(f"gate base: {len(heads)} passed runs of {workflow} on {branch} read (of {body.get('total_count')})", file=sys.stderr)
    return heads


def passed_heads_from(env: Mapping[str, str], http: tool_http.Http, workflow: str, branch: str) -> List[str]:
    """The passed runs' heads through the API `env` names (GITHUB_TOKEN, GITHUB_REPOSITORY, GITHUB_API_URL)."""
    token, repository = env.get("GITHUB_TOKEN", ""), env.get("GITHUB_REPOSITORY", "")
    if not token or not repository:
        raise NoBase("GITHUB_TOKEN and GITHUB_REPOSITORY are needed to read the passed runs")
    return github_passed_heads(http, repository, workflow, branch, token, env.get("GITHUB_API_URL", "https://api.github.com"))


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="the commit CI judges a push from")
    parser.add_argument("--workflow", default="")
    parser.add_argument("--after", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--since", default="")
    args = parser.parse_args(argv)
    env, files, http = tool_process.environment(), Files.here(), tool_http.UrllibHttp()  # the composition root
    try:
        registry = config.load(files, os.getcwd(), env)
    except (OSError, ValueError) as error:
        print(f"gate base: could not read the registry: {error}", file=sys.stderr)
        return 2
    workflow = args.workflow or registry.setting("gate-workflow")
    if not workflow:
        print("gate base: no --workflow and no `setting gate-workflow` in the registry", file=sys.stderr)
        return 2
    try:
        base = gate_base(args.after, args.branch, tool_git.SubprocessGitRepo.here(),
                         lambda: passed_heads_from(env, http, workflow, args.branch), args.since or None, workflow,
                         registry.setting("main-branch"), registry.setting("main-ref"))
    except NoBase as error:
        print(f"gate base: {error}", file=sys.stderr)
        return 2
    print(f"gate base: {base} (the last commit the gate passed, or the branch's fork point)", file=sys.stderr)
    print(base)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
