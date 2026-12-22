# agentctl, part `forge`: THE FORGE agentctl reads CI from -- GitHub, through the real `gh` CLI and api.github.com
# (`gh api`). Forgejo was switched off on 2026-10-31; GitHub is the only forge.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
import os
import re
import urllib.parse
import datetime
from typing import Any, Callable, Mapping, Sequence, cast
from agentctl.ports import Run
from agentctl.statefile import read_record
from agentctl.clock import wall_epoch
from agentctl.timefmt import iso_epoch, parse_time
from agentctl.storeknobs import knob_runners_page_cache
from agentctl.core import HOME, print_error
from agentctl.ghtally import gh_tally_shape
from agentctl.netretry import net_run
from agentctl.forgeapi import ForgeHTTPError, GH_CLI, forge_commit_time, gh_api_once, api, forge_env


GITHUB_WEB = "https://github.com"


def forge_argv(o_r: Any, *args: Any) -> list[str]:
    """[gh, *args, -R o_r]: `gh api` takes no -R (its path names the repo), every other gh command does."""
    if args and args[0] == "api":
        return [GH_CLI, *args]
    return [GH_CLI, *args, "-R", o_r]


def forge_run_url(o_r: str, number: int | str | None = None, run: Run | None = None) -> str | None:
    """A run's web page: by run id (the run's own url when it carries one)."""
    run = run or {}
    if run.get("url") or run.get("html_url"):
        return run.get("url") or run.get("html_url")
    rid = run.get("databaseId") or run.get("id")
    return f"{GITHUB_WEB}/{o_r}/actions/runs/{rid}" if rid not in (None, "") else None


# -- `gh run list` as conditional REST reads (2026-11-10)
# THE INSTALLATION QUOTA: on ci-runner every read of movies is the kinowo-lander App installation's, 5,000 an hour, shared
# with the external scheduler on monitoring-1 (movies infra/nix/files/scheduled_dispatch.py). It was exhausted on
# 2026-11-09 ~23:00-23:50Z, and the nightly recording's slot was lost; at 03:27-03:31Z on 11-10, with the fleet quiet,
# it was still spending ~42 requests a minute (~2,500 an hour, sampled from GET /rate_limit). The biggest share is the
# gate refresh: every 45 s, and within a tick of every push to main, five `gh run list` reads, and `gh run list` sends
# no If-None-Match (every call is charged) and costs two or three requests each: a `workflows/<file>` lookup before a
# `--workflow` list, a `workflows` page to name the runs, and a page per 100 runs. Read here instead, through api()'s
# conditional GET, a list GitHub has not changed since the last read is a 304 and free, and the lookups are gone.
# Only what this answers exactly is answered here: a --workflow that is a file name (a NAME needs gh's lookup), and the
# options below; anything else returns None and gh answers it.
RUN_LIST_FIELDS = {"databaseId": "id", "number": "run_number", "status": "status", "headSha": "head_sha",
                   "url": "html_url", "displayTitle": "display_title", "workflowName": "name",
                   "createdAt": "created_at", "updatedAt": "updated_at", "startedAt": "run_started_at",
                   "event": "event", "headBranch": "head_branch", "attempt": "run_attempt",
                   "workflowDatabaseId": "workflow_id"}
RUN_LIST_STATUSES = {"queued", "completed", "in_progress", "requested", "waiting", "pending", "action_required",
                     "cancelled", "failure", "neutral", "skipped", "stale", "startup_failure", "success", "timed_out"}


def _run_list_opts_parsed(rest: Any) -> Any:
    """{option: value} of a `run list` argv's flags (its --workflow, --branch, --limit, --json, --status, and their
    short forms), or None on an unknown flag, a missing value or a repeated option."""
    opts, i = {}, 0
    names = {"--workflow": "workflow", "-w": "workflow", "--branch": "branch", "-b": "branch", "--limit": "limit",
             "-L": "limit", "--json": "json", "--status": "status", "-s": "status"}
    while i < len(rest):
        name = names.get(rest[i])
        if name is None or i + 1 >= len(rest) or name in opts:
            return None
        opts[name] = rest[i + 1]
        i += 2
    return opts


def _run_list_values_ok(opts: Any) -> Any:
    """Whether the parsed `run list` options name only what REST can answer: known --json fields, a workflow file,
    a known --status."""
    return ("json" in opts and all(f in RUN_LIST_FIELDS or f == "conclusion" for f in opts["json"].split(","))
            and ("workflow" not in opts or opts["workflow"].endswith((".yml", ".yaml")))
            and ("status" not in opts or opts["status"] in RUN_LIST_STATUSES))


def _run_list_options(args: Any) -> Any:
    """{option: value} of a `run list` argv gh_json may answer from REST, or None."""
    opts = _run_list_opts_parsed(list(args[2:]))
    if opts is None or not _run_list_values_ok(opts):
        return None
    try:
        opts["limit"] = int(opts.get("limit", 20))
    except ValueError:
        return None
    return opts if opts["limit"] > 0 else None


# A RUN'S `name` IS ITS RUN-NAME (2026-11-11..12): GitHub's REST run carries the workflow's `run-name` as `name` when it
# has one, so every Identity takes run ("Identity takes (convergence run <id>)") read as a workflow of its own: outside
# the gate, its red keyed to one run that no later run could verify or clear (b059f05c70fa), stuck limits read for a
# name with no history (issues 20261111T121954, 20261111T182427, 20261112T011344). gh names a run by its workflow; so
# does this, from the repo's workflows page (a conditional GET, read again at most every WORKFLOW_NAMES_TTL s).
WORKFLOW_NAMES_TTL = 600


def _workflow_name_index(answer: Mapping[str, Any] | None) -> dict[int | str, str]:
    """{workflow id: name, workflow path: name} of a workflows page's answer (None or without `workflows`: none)."""
    flows = (answer or {}).get("workflows") or []
    return {k: w["name"] for w in flows if w.get("name") for k in (w.get("id"), w.get("path")) if k}


def read_workflow_names(o_r: str, kept: dict[int | str, str]) -> dict[int | str, str]:
    """o_r's workflows page as {workflow id: name, workflow path: name}; `kept` when it cannot be read (said)."""
    try:
        return _workflow_name_index(api(o_r, "GET", "actions/workflows", {"per_page": 100}))
    except (Exception, SystemExit) as e:
        print_error(f"forge: could not read {o_r}'s workflows ({str(e)[:120]}): runs keep their run-names")
        return kept


class WorkflowNames:
    """The repositories' workflows' names a run listing names its runs by, each read again at most every
    WORKFLOW_NAMES_TTL s: OWNED by the process's one reader of CI runs (ciruns.CiRuns, which cli builds), never a module
    global -- the gate lists runs every 45 s, and the workflows page is one more request each time."""

    def __init__(self, now: Callable[[], float]) -> None:
        self._now = now
        self._read: dict[str, tuple[float, dict[int | str, str]]] = {}  # o/r -> (when read, {workflow id or path: name})

    def of(self, o_r: str) -> dict[int | str, str]:
        """{workflow id: name, workflow path: name} of o_r's workflows: read again once WORKFLOW_NAMES_TTL s passed since
        the last read; the names last read when the page cannot be read ({} before any: a run then keeps REST's own
        `name`)."""
        now = self._now()
        at, names = self._read.get(o_r, (0.0, None))
        if names is not None and now - at < WORKFLOW_NAMES_TTL:
            return names
        self._read[o_r] = (now, read_workflow_names(o_r, names or {}))
        return self._read[o_r][1]

    def clear(self) -> None:
        self._read.clear()


def _run_list_page(o_r: Any, path: str, opts: Any, params: dict[str, Any]) -> list[Any]:
    """One page of runs; a REST failure as gh's own words (a workflow file not on the default branch: its 404)."""
    try:
        answer = api(o_r, "GET", path, params)
    except ForgeHTTPError as e:
        raise _run_list_failure(e, o_r, path, opts) from None
    return workflow_runs_of(answer)


def _run_list_failure(e: ForgeHTTPError, o_r: str, path: str, opts: dict[str, Any]) -> RuntimeError:
    """A REST failure of a run list page as gh's own words (a workflow file not on the default branch: its 404)."""
    if "workflow" in opts and re.search(r"HTTP 404|Not Found", str(e)):
        return RuntimeError(f"gh run list: HTTP 404: workflow {opts['workflow']} not found on the default "
                            f"branch (https://api.github.com/repos/{o_r}/{path})")
    return RuntimeError(f"gh run list: {e}")


def _run_list_request(opts: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """(the REST path, the filters) of a `run list`'s pages."""
    path = (f"actions/workflows/{urllib.parse.quote(opts['workflow'], safe='')}/runs" if "workflow" in opts
            else "actions/runs")
    params = {"exclude_pull_requests": "true"}
    params.update({k: opts[k] for k in ("branch", "status") if k in opts})
    return path, params


def _run_list_pages(o_r: Any, opts: Any) -> tuple[list[Any], bool]:
    """(the runs of the pages read until opts' limit, whether they are everything that matched)."""
    path, params = _run_list_request(opts)
    per = min(100, opts["limit"])
    runs: list[Any] = []
    page, last = 1, False
    while not last and len(runs) < opts["limit"]:
        batch = _run_list_page(o_r, path, opts, dict(params, per_page=per, page=page))
        runs += batch
        last = len(batch) < per  # a short page is the last one
        page += 1
    return runs, last and len(runs) <= opts["limit"]


def _run_list_shaped(r: Any, fields: list[str], names: Any) -> Any:
    """One REST run as gh prints it with --json fields."""
    out = {f: r.get(RUN_LIST_FIELDS[f]) for f in fields if f in RUN_LIST_FIELDS}
    if "workflowName" in fields:  # the WORKFLOW's name, as gh names it: REST's `name` is the run's run-name
        out["workflowName"] = names.get(r.get("workflow_id")) or names.get(r.get("path")) or r.get("name")
    if "conclusion" in fields:
        out["conclusion"] = r.get("conclusion") or ""  # gh prints a pending run's conclusion as ""
    return out


def forge_run_list(o_r: str, args: Sequence[str], workflow_names: WorkflowNames | None) -> "RunList | None":
    """`gh run list ...` (args from `run`), as gh prints it with --json, read through api(): None when it is not one
    this answers (gh is asked instead). A workflow file not on the default branch raises gh's own words for it. A
    listing asking workflowName names its runs by workflow_names (the process's, CiRuns'): one asked without them is a
    caller's mistake, refused."""
    opts = _run_list_options(args)
    if opts is None:
        return None
    fields = opts["json"].split(",")
    if "workflowName" in fields and workflow_names is None:
        raise TypeError("a run list asking workflowName names its runs by the process's WorkflowNames (CiRuns.listed)")
    runs, complete = _run_list_pages(o_r, opts)
    names = workflow_names.of(o_r) if workflow_names is not None and "workflowName" in fields else {}
    out = RunList(_run_list_shaped(r, fields, names) for r in runs[:opts["limit"]])
    out.complete = complete
    return out


# -- GitHub's runs as agentctl's run record
def github_run_status(status: str | None, conclusion: str | None) -> str:
    """A GitHub run's (status, conclusion) as one run status (success, failure, cancelled, skipped, running, waiting)."""
    if status != "completed":
        return "running" if status == "in_progress" else "waiting"
    return {"success": "success", "neutral": "success", "skipped": "skipped", "cancelled": "cancelled",
            "stale": "cancelled", "action_required": "waiting"}.get(conclusion or "", "failure")


def run_record(r: Run) -> Run:
    """A GitHub actions run as the record agentctl reads: GitHub's own fields, its status folded into one word, and
    workflow_id the workflow FILE's basename."""
    return {"id": r.get("id"), "run_number": r.get("run_number"), "head_sha": r.get("head_sha"),
            "head_branch": r.get("head_branch"), "status": github_run_status(r.get("status"), r.get("conclusion")),
            "html_url": r.get("html_url"), "event": r.get("event"), "created_at": r.get("created_at"),
            "workflow_id": os.path.basename(r.get("path") or "") or r.get("workflow_id")}


STATUS_INDEX_PROBE = 20  # newest completed runs read to see how far GitHub's status-filtered index has got


def forge_status_index_caught_up(o_r: str, created_at: Any) -> bool:
    """GitHub's status-filtered run index (`actions/runs?status=`, the listings checkpoll.py `remote_run_listed` and
    ci-runner's runner scheduler read) has caught up past a run created at `created_at`: its
    completed listing names a run updated at or after that. It LAGS (2026-12-02: ~23 min, movies-ratchet-unify
    re-queued 3 times): before it catches up, a run absent from it is not yet indexed, not a ghost. A creation unknown:
    True (the bound alone, as before); nothing listed or unreadable: False (unsure: never a ghost)."""
    created = iso_epoch(created_at) if created_at else None
    if created is None:
        return True
    try:
        runs = workflow_runs_of(api(o_r, "GET", "actions/runs", {"status": "completed", "per_page": STATUS_INDEX_PROBE}))
    except (Exception, SystemExit):
        return False
    return index_past(created, runs)


def index_past(created: float, runs: Sequence[Run]) -> bool:
    """Some listed run was updated at or after `created`."""
    return any((iso_epoch(r.get("updated_at")) or 0) >= created for r in runs)


# A LISTING IS NEVER PROOF OF ABSENCE (2026-11-20, the owner: "fix agentctl issues structurally"; 28 closed issues
# trusted what GitHub listed -- a run past the newest 50 or 200, a queued run GitHub's own listing left out, a job list
# from one attempt, a log cut short). A listing says whether it holds EVERYTHING that matched (RunList.complete: its
# last page came back short); absent from an incomplete one is "cannot tell", never "none". A run agentctl itself
# started is looked up by its own identity -- its workflow, branch and head sha, filtered by GitHub -- never by scanning
# the newest N (forge_find_run). tests/test_listings.py fails any run listing in lib/agentctl/ whose call site does not
# say, in a `# listing:` line, how it treats a run the listing left out.
class RunList(list[Run]):
    """A list of runs that knows whether it is everything that matched (`complete`)."""
    complete = False


def forge_actions_runs(o_r: str, workflow: str | None = None, run_number: int | str | None = None,
                       limit: int | str = 50) -> RunList:
    """The newest action runs (run_record), optionally of one workflow file or with one run number: a RunList, complete
    when GitHub's page held every match."""
    path = f"actions/workflows/{urllib.parse.quote(workflow, safe='')}/runs" if workflow else "actions/runs"
    per = 100 if run_number is not None else min(int(limit), 100)
    raw = workflow_runs_of(api(o_r, "GET", path, {"per_page": per}))
    return _runs_listed(raw, per, run_number, int(limit))


def _runs_listed(raw: list[Run], per: int, run_number: int | str | None, limit: int) -> RunList:
    """The newest `limit` of a page's runs (run_record), those of one run number when asked (GitHub filters runs by no
    number: the newest 100, matched here); complete when the page was short and held no more than `limit` matches."""
    runs = [run_record(r) for r in raw]
    if run_number is not None:
        runs = [r for r in runs if str(r["run_number"]) == str(run_number)]
    out = RunList(runs[:limit])
    out.complete = len(raw) < per and len(runs) <= limit
    return out


def workflow_runs_of(answer: Mapping[str, Any] | None) -> list[Run]:
    """The runs of a REST runs page's answer (None, or one without `workflow_runs`: none)."""
    runs: list[Run] = (answer or {}).get("workflow_runs") or []
    return runs


def runs_at_tip(runs: Sequence[Run], branch: str, head_sha: str) -> list[Run]:
    """The runs on `branch` (as a name or a ref) at `head_sha`, in the order given."""
    return [r for r in runs if r.get("head_sha") == head_sha and r.get("head_branch") in (branch, f"refs/heads/{branch}")]


def forge_find_run(o_r: str, workflow: str, branch: str, head_sha: str) -> Run | None:
    """The newest run of workflow file `workflow` on `branch` at `head_sha` (run_record), found by GitHub's own filters
    -- never a scan of the newest N, which a busy repo pushes it out of -- or None when GitHub has none."""
    path = f"actions/workflows/{urllib.parse.quote(workflow, safe='')}/runs"
    answer = api(o_r, "GET", path, {"branch": branch, "head_sha": head_sha, "per_page": 10})
    return newest_run([run_record(r) for r in runs_at_tip(workflow_runs_of(answer), branch, head_sha)])


def newest_run(runs: Sequence[Run]) -> Run | None:
    """The run with the highest id, None for none."""
    return max(runs, key=lambda r: int(r.get("id") or 0)) if runs else None


def forge_actions_run(o_r: str, rid: int | str) -> Run:
    """One action run (run_record); {} when GitHub has none."""
    r = api(o_r, "GET", f"actions/runs/{rid}") or {}
    return run_record(r) if r else {}


def forge_branches(o_r: str, prefix: str = "") -> list[tuple[str, str, datetime.datetime]]:
    """[(name, sha, commit time)] of the repo's branches starting with prefix (the time costs one commit read per
    matching branch, so only matching ones are read)."""
    out, page, per = [], 1, 100
    while True:
        bs = api(o_r, "GET", "branches", {"per_page": per, "page": page}) or []
        for b in bs:
            if not b["name"].startswith(prefix):
                continue
            sha = b["commit"]["sha"]
            out.append((b["name"], sha, forge_commit_time(o_r, sha)))
        if len(bs) < per:
            return out
        page += 1


def forge_branch_sha(o_r: str, name: str) -> str:
    branch = api(o_r, "GET", f"branches/{urllib.parse.quote(name, safe='')}")
    if branch is None:
        raise ForgeHTTPError(f"branches/{name}: no answer")
    return str(branch["commit"]["sha"])


def forge_delete_branch(o_r: str, name: str) -> None:
    """Delete a branch through the API (its ref)."""
    api(o_r, "DELETE", f"git/refs/heads/{urllib.parse.quote(name, safe='/')}")


def gh_json(o_r: str, *args: str, workflow_names: WorkflowNames | None = None) -> Any:
    """A JSON read through gh (lib/agentctl/forge.py). A `run list` is answered from the REST API with conditional
    GETs instead (forge_run_list, its runs named by workflow_names), when it can be, and so is a bare
    `api repos/<o_r>/...` read."""
    listed = forge_run_list(o_r, args, workflow_names) if args[:2] == ("run", "list") else None
    if listed is not None:
        return listed
    # A bare `gh api repos/<o_r>/...` read is a GET: through api()'s conditional GET, free (304) when unchanged
    # (2026-11-10's tally: branch_exists, the retire reads and ci-why's commit reads sent no If-None-Match)
    if len(args) == 2 and args[0] == "api" and args[1].startswith(f"repos/{o_r}/"):
        return gh_api_once(o_r, "GET", args[1][len(f"repos/{o_r}/"):])
    env = forge_env(o_r, kind="gh " + " ".join(gh_tally_shape(a) for a in args[:3]))
    r = net_run(f"gh {' '.join(args[:3])}", forge_argv(o_r, *args), capture_output=True, text=True, env=env,
                timeout=GH_JSON_TIMEOUT)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)}: {r.stderr.strip()[:300]}")
    return json.loads(r.stdout)


GH_JSON_TIMEOUT = 90  # a read must fail, not hang a step


RUN_FIELDS = "databaseId,number,status,conclusion,headSha,url,displayTitle,workflowName,createdAt,updatedAt,event"


RED_CONCLUSIONS = ("failure", "timed_out")


RUNNERS_PAGE_MAX_AGE = 5 * 60  # ci-runners-page reads GitHub's runners and jobs every ~15 s


def runner_queue(now_: float | None = None) -> dict[str, Any] | None:
    """ci-runners-page's last good read of ci-runner (`running` tasks per runner, `waiting_jobs` per label, each runner's
    `limits`), or None when it is missing or older than RUNNERS_PAGE_MAX_AGE."""
    # the runners page's stamp is another process's wall time: now_, else the wall
    return fresh_runner_queue(read_record(runners_page_path(knob_runners_page_cache())), wall_epoch() if now_ is None else now_)


def runners_page_path(configured: str | None) -> str:
    """Where the runners page keeps its last good read: the configured file, else the page's own cache."""
    return configured or f"{HOME}/.cache/ci-runners-page/last-good.json"


def fresh_runner_queue(q: dict[str, Any] | None, now: float) -> dict[str, Any] | None:
    """The page's record `q` when its `ok` stamp is at most RUNNERS_PAGE_MAX_AGE before `now`; None when older, unstamped
    or unreadable."""
    if q is None:
        return None
    try:
        fresh = now - float(q["ok"]) <= RUNNERS_PAGE_MAX_AGE
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return q if fresh else None


# A RUN THAT DID NOTHING IS NO SAMPLE (issues 20261101T101427-e15fe1, 20261108T205920-0e4015): Order independence #27
# took 31 s with every real job skipped, and Identity takes' first runs failed in ~3 min, so the p90 fell to the floor
# and healthy 40-min runs were stuck reds. A finished run shorter than STUCK_SAMPLE_MIN tells nothing of how long the
# workflow takes: it is left out of the p90, and the stuck line says how many runs the limit came from.
STUCK_SAMPLE_MIN = 5 * 60


def stuck_durations(runs: list[dict[str, Any]]) -> list[float]:
    """The durations of the finished runs that ran (STUCK_SAMPLE_MIN or longer)."""
    durs: list[float] = []
    for r in runs:
        if r.get("status") == "completed" and r.get("createdAt") and r.get("updatedAt"):
            try:
                dur = parse_time(r["updatedAt"]).timestamp() - parse_time(r["createdAt"]).timestamp()
            except (ValueError, TypeError):
                continue
            if dur >= STUCK_SAMPLE_MIN:
                durs.append(dur)
    return durs


UNDECIDED = ("cancelled", "skipped", "neutral", "")


def is_cancelled(r: dict[str, Any]) -> bool:
    return r.get("status") == "completed" and (r.get("conclusion") or "") in UNDECIDED


def run_id_of_number(o_r: str, n: int | str) -> int | None:
    """The run id whose run NUMBER (run_number, the #N of every link) is n, or None."""
    try:
        # listing: the newest 100 matched by number (GitHub filters by none); None is 'not found', callers fall back
        runs = forge_actions_runs(o_r, run_number=n, limit=5)
    except (Exception, SystemExit):
        return None
    return run_id_numbered(runs, n)


def run_id_numbered(runs: Sequence[Run], n: int | str) -> int | None:
    """The id of the first run whose run number is n, or None."""
    hit = next((x for x in runs if str(x.get("run_number")) == str(n)), None)
    return cast("int | None", hit and hit.get("id"))


