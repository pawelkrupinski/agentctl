# agentctl, part `redseen`: what is red now: one observation per key from the CI snapshot, stuck and unkicked runs,
# and everything red on main (red_observe) with main's own local-checks red (reds/local.json)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.procrunner import process_runner
from agentctl.statefile import read_record
from agentctl.statemachines import is_terminal
from agentctl.clock import wall_epoch
from agentctl.timefmt import parse_time
from agentctl.redknobs import knob_unkicked_after
from agentctl.core import attempt, git, print_error, remote
from agentctl.workflows import LOCAL_FLOW
from agentctl.classify import norm_line
from agentctl.agewords import fmt_age
from agentctl.gitrepo import commit_known, commit_time
from agentctl.repos import gated_repo, slug
from agentctl.paths import reds_dir
from agentctl.forge import RED_CONCLUSIONS
from agentctl.context import Context
from agentctl.ciwhy import gate_from_snap, gate_report_only, gate_runs, outside_from_snap
from agentctl.runsigs import classifier_version, run_names, signature
from agentctl.redrecord import RedEpisode, red_key, red_what, streak_budget
from agentctl.red import STUCK_FACTOR, red_close
from agentctl.waiting import UnreadGate
from agentctl.branchreds import branch_reds, entry_predicts
import os
import subprocess
import time
from typing import Any



# -- what is red now: one observation per key, from the CI-state snapshot
def red_units(o_r, name, decided, runs, sigs, gate, budget=None):
    """The failing jobs of one red run as units: [{workflow, job, kind, line, run, runs, names, gate}]. budget: the
    tick's re-reads of stale streak signatures (a one-element list; default knobs.STREAK_REREADS)."""
    episode = RedEpisode(o_r, name, runs, budget if budget is not None else streak_budget())
    sigs = [s for s in sigs if s.get("kind") != "incomplete"]  # a `verdict complete` beside a real failure is no red
    # (job_is_verdict_report: reporting only)
    units = [{"workflow": name, "job": s["job"], "kind": s["kind"], "line": s["line"], "run": decided, "runs": runs,
              "names": episode.failing(s["job"], s["line"], decided), "gate": gate} for s in sigs]
    if not units:  # no failed job listed (or none readable): the run itself is the red
        units.append({"workflow": name, "job": "?", "kind": "unclear", "line": "", "run": decided, "runs": runs,
                      "names": set(run_names(decided)), "gate": gate})
    return units


def sigs_no_verdict(sigs):
    """A run's signatures say it decided nothing: its only failures are `verdict complete` (kind incomplete)."""
    return {s.get("kind") for s in sigs or []} == {"incomplete"}


def gate_red_units(o_r, rows, others=(), rereads=None):
    """The red units of ci-why's rows: [(name, decided, runs, gate)] -> units (signatures read, cached; at most
    `rereads` (knobs.STREAK_REREADS) stale streak runs read again per call -- the tick's; the status line's summary none)."""
    units = []
    budget = streak_budget() if rereads is None else [rereads]
    for name, decided, runs, gate in list(rows) + list(others):
        if not decided or decided.get("conclusion") not in RED_CONCLUSIONS:
            continue
        sigs, _unread = RedEpisode(o_r, name, runs, budget).reference_sigs(decided)  # unread: said and kept there
        if sigs_no_verdict(sigs):
            continue  # an incomplete run (only `verdict complete` failed): no verdict, no red, no fixer
        units += red_units(o_r, name, decided, runs, sigs, gate, budget)
    return units


KIND_ORDER = {"test": 0, "unclear": 1, "infra": 2}


def lineless_failure(line: Any) -> bool:
    """A failure line that says nothing of its own: empty, or only the name of a step that failed."""
    return not norm_line(line) or str(line).startswith("step failed:")


def unit_key(u: dict[str, Any]) -> str:
    """The red key of a unit. An infra-shaped failure with no error line of its own (a runner, a crashed leg, a timing
    report that failed because others did) is ONE red for the workflow's run, never one per job: one cause, one fixer."""
    if u.get("key"):
        return u["key"]
    if u["kind"] in ("infra", "unclear") and lineless_failure(u.get("line")):
        return red_key(u["workflow"], "infra", "infra-shaped, no error line")
    return red_key(u["workflow"], u["job"], u["line"])


def new_observation(key: str, u: dict[str, Any]) -> dict[str, Any]:
    """The first observation of the red `key`, from its unit."""
    run = {k: u["run"].get(k) for k in ("number", "databaseId", "headSha", "createdAt", "updatedAt")}
    red_kind = u.get("red_kind") or ("predicts" if u.get("predicts") else "local" if u["workflow"] == LOCAL_FLOW
                                     else "gate" if u["gate"] else "outside")
    return {"key": key, "workflow": u["workflow"], "jobs": [u["job"]], "job": u["job"], "kind": u["kind"],
            "line": (u.get("line") or "")[:300], "run": run, "names": set(u.get("names") or ()),
            "gate": bool(u["gate"]), "red_kind": red_kind, "predicts": u.get("predicts"), "runs_list": u.get("runs") or []}


def red_obs_of_units(units):
    """{key: observation}: the units grouped by key (a matrix of jobs failing the same way is one red)."""
    obs = {}
    for u in sorted(units, key=lambda u: KIND_ORDER.get(u["kind"], 1)):
        key = unit_key(u)
        o = obs.get(key)
        if o is None:
            obs[key] = new_observation(key, u)
        else:
            o["jobs"] = sorted(set(o["jobs"]) | {u["job"]})
            o["names"] |= set(u.get("names") or ())
    return obs


def stuck_obs(snap):
    """Audit #8: the snapshot's stuck runs (undecided past STUCK_FACTOR x their workflow's p90) as infra reds."""
    units = []
    for s in (snap or {}).get("stuck") or []:
        if s.get("queued") or s.get("waits_on"):
            continue  # waiting its turn behind busy runners, or on the run it dispatched: not a stuck run
        r = s["run"]
        units.append({"key": red_key(s["name"], "stuck", "stuck run"), "workflow": s["name"], "job": "stuck",
                      "kind": "infra", "red_kind": "stuck-run", "gate": s["name"] in {g["name"] for g in snap.get("gate") or []},
                      "line": f"run #{r.get('number')} undecided for {fmt_age(s['age'])} (limit {fmt_age(s['limit'])}"
                              + (f", {s['limit_from']})" if s.get("limit_from") else ")"),
                      "run": r, "runs": [], "names": run_names(r)})
    return red_obs_of_units(units)


# (suite, its paths, their matcher, who dispatches it): Main kicks the convergence when the paths change, and the
# convergence's preflight dispatches Identity takes (its takes rows, split out 2026-11-08) under the same condition
CONVERGENCE_PATHS = (".github/convergence-paths.txt", ".github/actions/changed-paths/matches.sh")
UNKICKED = {"pawelkrupinski/movies": [("Identity model convergence", *CONVERGENCE_PATHS, "Main's kick-convergence"),
                                      ("Identity takes", *CONVERGENCE_PATHS, "convergence's preflight")]}


def convergence_relevant(repo, base, head, paths_file, matcher):
    """True / False: does base..head touch a path that can change the suite's verdict (main's own list and matcher)?
    None when it cannot be told here."""
    import tempfile
    d = git(repo, "diff", "--name-only", base, head, check=False)
    if d.returncode != 0:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        files = {}
        for name, path in (("paths", paths_file), ("matcher", matcher)):
            r = git(repo, "show", f"{head}:{path}", check=False)
            if r.returncode != 0:
                return None
            files[name] = os.path.join(tmp, name)
            with open(files[name], "w") as f:
                f.write(r.stdout)
        try:
            r = process_runner().run(["bash", files["matcher"], files["paths"]], input=d.stdout, capture_output=True, text=True,
                               timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
    out = r.stdout.strip()
    return True if out == "true" else False if out == "false" else None


def unkicked_obs(o_r, repo, snap, now_=None):
    """THE MISSING RUN IS A RED (2026-10-28: main had no convergence run for six hours while its kick diffed against a
    measurement's run): origin/main's head, when it touches the suite's paths since the suite's newest MAIN run and is
    older than UNKICKED_AFTER, with no main run of the suite started since it, is an infra red until one runs. Each
    suite of UNKICKED is judged alone."""
    units = []
    for spec in UNKICKED.get(o_r) or []:
        u = unkicked_unit(repo, snap, now_, *spec)
        if u:
            units.append(u)
    return red_obs_of_units(units) if units else {}


def unkicked_push(repo: Any) -> tuple[str, float] | None:
    """(origin/main's head, its commit time) in this clone, or None when either cannot be read."""
    head = git(repo, "rev-parse", f"refs/remotes/{remote()}/main", check=False).stdout.strip()
    ct = commit_time(repo, head) if head else None
    return (head, ct) if head and ct is not None else None


def touches_suite_paths(repo: Any, base: Any, head: str, paths_file: str, matcher: str) -> bool:
    """Is `base` (the suite's newest main run's commit, known in this clone) .. head a change to the suite's paths?"""
    return bool(base) and commit_known(repo, base) \
        and convergence_relevant(repo, base, head, paths_file, matcher) is True


def kick_overdue(newest: dict[str, Any], ct: float, t: float) -> bool:
    """Is the push (commit time ct) older than UNKICKED_AFTER at `t` with no run of the suite since: its newest run
    `newest` was created before the push (an unreadable creation time: nothing to judge)?"""
    if t - ct < knob_unkicked_after():
        return False
    return not attempt(lambda: parse_time(newest.get("createdAt")).timestamp() >= ct, True,
                       catch=(ValueError, TypeError, AttributeError))


def suite_runs(snap: dict[str, Any], name: str) -> list[Any]:
    """The snapshot's runs on main of gate workflow `name`, newest first."""
    return next((g.get("runs") or [] for g in snap.get("gate") or [] if g["name"] == name), [])


def unkicked_unit(repo, snap, now_, name, paths_file, matcher, kicker):
    """unkicked_obs's red unit for one suite, or None."""
    runs = suite_runs(snap, name) if repo and snap else []
    pushed = unkicked_push(repo) if runs else None
    t = now_ if now_ is not None else wall_epoch()  # against a commit time
    if not pushed or not kick_overdue(runs[0], pushed[1], t):
        return None
    head, ct = pushed
    newest = runs[0]
    if not touches_suite_paths(repo, newest.get("headSha"), head, paths_file, matcher):
        return None
    return unkicked_red(name, kicker, head, newest, t - ct)


def unkicked_red(name: str, kicker: str, head: str, newest: dict[str, Any], age: float) -> dict[str, Any]:
    """The red unit of suite `name` not kicked: origin/main's `head` is `age` seconds old and `newest` is its newest run."""
    return {"key": red_key(name, "kick", "convergence not kicked"), "workflow": name, "job": "kick", "kind": "infra",
            "red_kind": "stuck-run", "gate": True,
            "line": f"no {name} run on main for {head[:10]} ({fmt_age(age)} after it; the newest is "
                    f"#{newest.get('number')} on {str(newest.get('headSha'))[:10]}): {kicker} did not dispatch it",
            "run": {"number": f"unkicked-{head[:10]}", "databaseId": None, "headSha": head}, "runs": [], "names": set()}


def red_rekeyed(d, obs):
    """A line-less or unreadable red whose own run is now read in full under other keys (its jobs merged into the run's
    one infra red, or its failed jobs read at last): superseded by that red, never 'cleared by a newer run'."""
    if d["key"] in obs or not (d.get("job") == "?" or lineless_failure(d.get("line"))):
        return False
    rid = (d.get("last_run") or {}).get("databaseId")
    same_run = [o for o in obs.values() if o["workflow"] == d.get("workflow") and o["run"].get("databaseId") == rid]
    return bool(same_run) and all(o["job"] != "?" for o in same_run)


RED_DERIVED_FIELDS = ("holder", "fix", "block", "cause", "until", "tier", "priority")  # the tick's to set, from the state


def red_import_merge(into, other):
    """One red's data from two spells of it: `other`'s history kept (fix, refuted, attempts, author, ...), the runs and
    jobs united, the newer last run and the earlier opening -- the red's NAMES are what links a Fixes-Red change to it."""
    by_id = lambda r: int((r or {}).get("databaseId") or 0)
    m = {**into, **{k: v for k, v in other.items() if v not in (None, [], {}, "") and not into.get(k)
                    and k not in RED_DERIVED_FIELDS}}
    m["last_run"] = max((into.get("last_run"), other.get("last_run")), key=by_id) or into.get("last_run")
    return {**m, **red_import_history(into, other), **red_import_unions(into, other)}


def red_import_unions(into: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """The runs and jobs of both spells of a red, united."""
    return {"runs": sorted(set(map(str, into.get("runs") or [])) | set(map(str, other.get("runs") or []))),
            "jobs": sorted(set(into.get("jobs") or []) | set(other.get("jobs") or []))}


def red_import_history(into: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """The merged red's opening (the earlier), attempts (the most) and history (`other`'s first, then `into`'s own)."""
    opened = [float(x) for x in (into.get("opened_at"), other.get("opened_at")) if x]
    theirs = other.get("history") or []
    return {**({"opened_at": min(opened)} if opened else {}),
            "attempts": max(int(into.get("attempts") or 0), int(other.get("attempts") or 0)),
            "history": theirs + [h for h in into.get("history") or [] if h not in theirs]}


def red_merge_rekeyed(store, active, obs):
    """Reds keyed apart that the classifier now reads as ONE failure: an open red keyed by an OLDER classifier (its
    `classifier`, recorded when it was opened or last observed) whose key is not observed any more,
    while a run of its own now fails the same job under another open red's key (the streak's signatures read again by
    this classifier), is merged into that red -- its runs (the names a `Fixes-Red:` change links by), history, refuted
    fixes and attempts kept -- and closed as re-keyed. Verify scrape recording #2406 (a WARN line), #2481 (a
    FileNotFoundException) and #2493 (the GermanyConvergenceSpec annotation) were one failure as three reds, and the
    fix waiting under `Fixes-Red: 2406` never held #2493's. Returns what it did; `active` is updated in place."""
    acts = []
    cv = classifier_version()
    for key, it in list(active.items()) if obs else ():
        d = it["data"]
        if key in obs or is_terminal("red", it["state"]) or d.get("red_kind") in ("local", "stuck-run", "predicts") \
                or d.get("classifier") == cv:
            continue  # keyed by THIS classifier: a re-read of its run under other keys clears nothing (cf. red_gone)
        into = rekey_target(active, obs, key, d)
        if into:
            acts.append(merge_rekeyed(store, active, key, it, into))
    return acts


def red_seen_job_names(d: dict[str, Any]) -> set[str]:
    """The names of the jobs a red's data holds (those seen, else its jobs, else its one job), `?` aside."""
    return {str(j) for j in d.get("jobs_seen") or d.get("jobs") or [d.get("job")] if j and j != "?"}


def shares_run_and_job(o: dict[str, Any], runs: set[str], jobs: set[str]) -> bool:
    """Does observation o name one of the run names `runs` and hold one of the job names `jobs`?"""
    return bool(runs & set(map(str, o.get("names") or ())) and jobs & set(o.get("jobs") or ()))


def rekey_target(active: dict[str, Any], obs: dict[str, Any], key: str, d: dict[str, Any]) -> dict[str, Any] | None:
    """The observation of another open red of the workflow that red `key` (data d) is now the same failure as -- one of
    its own runs' names, and one of its jobs, among that red's -- or None."""
    runs = set(map(str, d.get("runs") or []))
    jobs = red_seen_job_names(d)
    into = [o for o in obs.values() if o["key"] != key and o["key"] in active and o["workflow"] == d.get("workflow")]
    return next((o for o in into if shares_run_and_job(o, runs, jobs)), None)


def merge_rekeyed(store: Any, active: dict[str, Any], key: str, it: dict[str, Any], into: dict[str, Any]) -> str:
    """Merge red `key` (item it) into the open red of observation `into`, close it as re-keyed, update `active`; the
    line saying so."""
    d = it["data"]
    runs = set(map(str, d.get("runs") or []))
    target = store.item("red", active[into["key"]]["id"])
    td = target["data"]
    merged = red_import_merge(td, d)
    merged["refuted"] = sorted(set(td.get("refuted") or []) | set(d.get("refuted") or []))
    merged["merged_from"] = sorted(set(td.get("merged_from") or []) | {key})
    store.update_item("red", target["id"], target["version"],
                      {k: v for k, v in merged.items() if k not in RED_DERIVED_FIELDS and k != "key"})
    active[td["key"]] = store.item("red", target["id"])
    red_close(store, store.item("red", it["id"]), "cleared",
              f"re-keyed: the same failure as red {td['key']} ({red_what(td)}), merged into it with its runs "
              f"{', '.join(sorted(runs))}")
    active.pop(key, None)
    return f"merged red {key} ({red_what(d)}) into {td['key']}: one failure, re-keyed"


def red_gone_why(d, obs):
    """Why red_gone holds, for the cleared red's line."""
    if obs is not None and red_rekeyed(d, obs):
        return "re-keyed: its run's failures are held by the run's other reds"
    return "a newer decided run on main does not fail this way"


def red_gone(it, obs, snap):
    """The observation that opened the red, now negative: True when a NEWER decided run of its workflow does not fail
    this way (local: main's local checks no longer fail it; stuck: no stuck run; a branch prediction: gone)."""
    d = it["data"]
    if d["key"] in obs:
        return False
    if red_rekeyed(d, obs):
        return True
    if d.get("red_kind") == "flake":
        return False  # a flake is already gone: only its fix ends it
    if d.get("red_kind") in ("local", "stuck-run", "predicts"):
        return True
    return cleared_by_latest_run(d, snap)


def cleared_by_latest_run(d: dict[str, Any], snap: Any) -> bool:
    """Has the workflow's latest decided run on main left red `d` behind? ONLY a newer DECIDED run of the same workflow
    ON MAIN clears it (the snapshot's `latest` reads main's runs only; a branch or measure run never counts) -- or its
    OWN run, rerun green (issue 20261112T164528-14afee: core #987's attempt 2 concluded success, same databaseId, and the
    red was re-dispatched): cleared, and red_flake_check opens its flake when no commit between can have fixed it (a
    rerun to green is a flake, never a fix)."""
    last = ((snap or {}).get("latest") or {}).get(d.get("workflow"))
    if not last or last.get("headBranch", "main") != "main":
        return False
    own, newest = int((d.get("last_run") or {}).get("databaseId") or 0), int(last.get("databaseId") or 0)
    return newest > own or newest == own and last.get("conclusion") == "success"


def gate_reds(repo: str, *, ctx: Context) -> set[str]:
    """The ids (run numbers and run ids) of the gating workflows' red runs on main; empty when green or not gated. A
    report-only red (gate_report_only: red only in the registry's unproven jobs) holds no push.
    When the gate cannot be read: {GATE_UNREAD}, which every caller takes as RED -- a production change waits, the
    processor takes no batch (the owner, 2026-10-27: an unread gate is never green; at 08:05Z a launchd processor with
    no token read it as green, and the hook, with no token either, skipped its own gate: a push onto red #2047)."""
    try:
        o_r = slug(repo)
        if not gated_repo(o_r):
            return set()
        reds = set()
        for name, decided, _newer, _streak in gate_runs(o_r, ctx=ctx):
            if decided and decided.get("conclusion") != "success" and not gate_report_only(o_r, name, decided, ctx=ctx)[0]:
                reds |= {str(decided.get("number")), str(decided.get("databaseId"))} | episode_names(o_r, name, decided, runs=ctx.runs)
        return reds
    except (Exception, SystemExit) as e:  # SystemExit: NoToken
        why = str(e).replace("agentctl: ", "")[:200]
        print_error(f"could not read the gate ({why}): taken as RED until it is read")
        return UnreadGate(why)


# A FIX MATCHES THE RED IT FIXES, NOT ONE RUN NUMBER (2026-11-05). Every push that lands while main is red (tools-only
# commits land freely) starts a new run failing the same way, so a fix naming the run it was written against was
# stranded WAITING once the next run went red: a red owner's fixes named Main #2164, then #2172, while the gate read
# #2173, then #2174; main stayed red ~5.5 h until the fix was re-trailered by hand, twice. Now a `Fixes-Red:` counts
# when it names ANY run of the CURRENT red EPISODE: the workflow's failed runs on main since its last green (the red
# streak) that share a failure signature with its newest red run -- the names red_units links a red item by. A run of
# an older episode (main went green since) never counts. movies' pre-push judges the same rule from gh's run list and
# failed job names (episode_reds there).
def episode_names(o_r, name, decided, *, runs):
    """The names (numbers and ids) of workflow `name`'s red streak runs on main that fail the way its newest decided red
    run does: RedEpisode.of_run (its signatures unread: only that run, and `episode_unread` says why)."""
    return set(RedEpisode(o_r, name, runs.main_runs_of(o_r).gate.get(name) or [], streak_budget()).of_run(decided).names)


def predict_units(o_r, snap):
    """Red units for the branch reds that PREDICT MAIN RED: gate reds (claimed, RED UNCLAIMED, dispatched) before main
    fails. Their signatures are the run's: main failing the same way later is the same red."""
    units = []
    for e in branch_reds(snap):
        if not entry_predicts(e):
            continue
        run = dict(e["run"], headBranch=e["branch"], workflowName=e["workflow"])
        for u in gate_red_units(o_r, [(e["workflow"], run, [run], True)]):
            u["predicts"] = e["branch"]
            units.append(u)
    return units


def red_observe(o_r, repo, snap, *, ctx):
    """{key: observation} of everything red on main now: the gate, every other workflow (its newest decided run, audit
    #7), main's local checks, the branch runs that predict main red, and the stuck runs (audit #8). A report-only gate
    run's reds (gate_report_only) are outside the gate's."""
    gate, outside, mine = gate_from_snap(snap, runs=ctx.runs), outside_from_snap(snap, runs=ctx.runs), ctx.runs.main_runs_of(snap["repo"])
    rows = [(n, d, mine.gate.get(n, []), not gate_report_only(o_r, n, d, ctx=ctx)[0]) for n, d, _nw, _s in gate]
    others = [(n, r, mine.outside.get(n, []), False) for n, r, _s, _c in outside]
    units = gate_red_units(o_r, rows, others) + local_units(repo) + predict_units(o_r, snap)
    obs = red_obs_of_units(units)
    obs.update(stuck_obs(snap))
    try:
        obs.update(unkicked_obs(o_r, repo, snap))
    except (Exception, SystemExit) as e:
        print_error(f"red: could not tell whether the convergence was kicked ({str(e)[:120]})")
    return obs


def local_red():
    return read_record(reds_dir("local.json")) or {}


def current_main(repo):
    r = git(repo, "rev-parse", "--verify", "-q", f"{remote()}/main", check=False) if repo else None
    return r.stdout.strip() if r is not None and r.returncode == 0 else None


def local_stale(repo):
    """origin/main's sha when the recorded local red was computed on an older one (the record is stale), else None."""
    rec = local_red()
    if not rec.get("checks"):
        return None
    cur = current_main(repo)
    return cur if cur and cur != rec.get("main") else None


def local_units(repo=None):
    """main's own local-checks red (reds/local.json) as red units: one per failing check, run `local`. A record
    computed on an older main is stale: no units (shown as `stale, rechecking`, never RED)."""
    if repo and local_stale(repo):
        return []
    rec = local_red()
    units = []
    for check, c in sorted((rec.get("checks") or {}).items()):
        line = (c.get("lines") or [""])[0]
        s = {"job": check, "kind": "test", "line": line, "sig": signature(LOCAL_FLOW, check, line)}
        run = {"number": "local", "databaseId": f"local-{str(c.get('main'))[:10]}", "headSha": c.get("main"),
               "status": "completed", "conclusion": "failure"}
        units += red_units("?", LOCAL_FLOW, run, [], [s], True)
    return units
