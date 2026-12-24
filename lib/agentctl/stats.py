# agentctl, part `stats`: the pipeline's statistics, one structured record per finished thing, in VictoriaLogs: the pass that sends them, the gate runs walked, the store queried back
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
import re
import sys
from typing import Any, Iterable, TextIO
from agentctl.ports import Item, StatsStore, TimeSource
from agentctl.timefmt import iso_at
from agentctl.statemachines import is_terminal
from agentctl.statsrecords import stat_number, landing_records, state_spans, watch_record
from agentctl.core import print_error, git, host_role, dir_exists
from agentctl.waitingdir import ChangeRecords, wlog
from agentctl.gating import gate_flows
from agentctl.statsepisodes import condition_record, gate_run_record, owner_decision_record, red_record
from agentctl.watchknobs import knob_stats_every, knob_stats_pass_bound, knob_stats_per_pass, knob_stats_settle
from agentctl.storeknobs import knob_stats_url


STATS_GATE_LOOKBACK = 3 * 86400   # s of gate runs each pass looks at (markers dedupe)
STATS_GATE_HISTORY = 120 * 86400  # s of gate runs the first passes walk back (the collector backfilled 90 days)
STATS_URL_SERVER = "http://victoria-logs-ci.service.consul:9429"
# BY WORKFLOW FILE, NOT RUN NAME (2026-11-17: 8 Identity takes records in all, the last on 11-14): a run's `workflow`
# is its run-name -- every convergence-dispatched Identity takes run reads "Identity takes (convergence run <id>)" --
# so the gate runs are matched by their file, the record named by the gate workflow's own name. THE GATE is movies'
# gating checks registry (ciwhy.py gate_flows), read when a pass runs.
STATS_GATE_WALK = "stats_gate_from2"  # meta: the history walk's cursor (2: walked again for the runs the name missed)
STATS_GATE_REPO = "pawelkrupinski/movies"
CI_FIELDS = ("kind, repo, workflow, run_id, run_number, run_attempt, sha, event, run_conclusion, job, conclusion, "
             "queue_s, duration_s, start, end, wall_s, path_queue_s, path_work_s, critical_path, runner_min")


def stats_url():
    """Where the records go: $AGENTCTL_STATS_URL ('off' disables), else victoria-logs-ci on ci-runner; None elsewhere."""
    return stats_destination(knob_stats_url(), host_role())


def stats_destination(configured: str | None, role: str) -> str | None:
    """The configured url ('off': none), else victoria-logs-ci for the server role, none elsewhere."""
    if configured:
        return None if configured == "off" else configured.rstrip("/")
    return STATS_URL_SERVER if role == "server" else None


def stats_post(url: str, records: Iterable[dict[str, Any]]):
    """POST records to VictoriaLogs' JSON-line insert API (historical _time is kept). Raises on a failure."""
    import urllib.request
    body = "\n".join(json.dumps(r, sort_keys=True) for r in records).encode()
    q = "_stream_fields=source,record&_time_field=_time&_msg_field=_msg"
    req = urllib.request.Request(f"{url}/insert/jsonline?{q}", data=body, method="POST",
                                 headers={"Content-Type": "application/stream+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()


def stats_query(url: str, query: str, start: float | None = None, end: float | None = None, limit: int = 5000) -> list[dict[str, Any]]:
    """A LogsQL query's rows (dicts); raises on a failure."""
    import urllib.request
    req = urllib.request.Request(f"{url}/select/logsql/query", data=logsql_form(query, start, end, limit), method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return logsql_rows(r.read().decode())


def logsql_form(query: str, start: float | None, end: float | None, limit: int) -> bytes:
    """The POST body of a LogsQL query: its text, row limit and, when given, its time window."""
    import urllib.parse
    form = {"query": query, "limit": str(limit)}
    if start is not None:
        form["start"] = iso_at(start)
    if end is not None:
        form["end"] = iso_at(end)
    return urllib.parse.urlencode(form).encode()


def logsql_rows(text: str) -> list[dict[str, Any]]:
    """The rows (dicts) of a LogsQL answer: one JSON object per non-blank line."""
    return [json.loads(line) for line in text.splitlines() if line.strip()]


# ---------------------------------------------------------------- the pass (the reconciler's `stats` step)
def item_events(st: StatsStore, typ: str, iid: str):
    """The item's events, in order."""
    if hasattr(st, "item_events"):
        return st.item_events(typ, iid)
    return [e for e in st.events(after=0, limit=10 ** 7) if e.get("item_type") == typ and e.get("item_id") == iid]


def _change_range(entry: Any, d: Any) -> Any:
    """(base, tip) of a change: the entry's and the decision's, the first each names."""
    base = entry.get("checked_base") or entry.get("base") or d.get("base")
    tip = d.get("landed_sha") or entry.get("tip") or d.get("tip") or entry.get("head") or d.get("head")
    return base, tip


def change_paths(repo: Any, entry: Any, d: Any) -> Any:
    """The change's files, from the clone (its base..tip); None when its commits are not here."""
    span = diffable_range(repo, entry, d)
    if not span:
        return None
    if not dir_exists(repo):
        return None
    r = git(repo, "diff", "--name-only", *span, check=False)
    return diff_names(getattr(r, "returncode", 1), r.stdout)


def diffable_range(repo: str | None, entry: dict[str, Any], d: dict[str, Any]) -> tuple[str, str] | None:
    """(base, tip) of the change when a clone and both commits are named, else None."""
    base, tip = _change_range(entry, d)
    return (base, tip) if repo and base and tip else None


def diff_names(returncode: int, stdout: str) -> list[str] | None:
    """The file names `git diff --name-only` printed; None when git failed."""
    return [p for p in stdout.splitlines() if p] if returncode == 0 else None


def check_runs_of(url: str, change_id: str, around: tuple[float, float]) -> list[dict[str, Any]]:
    """The change's precommit-check runs (source:ci): [{run_id, path_queue_s, path_work_s, wall_s, start, jobs}]."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", change_id):  # a regexp without metacharacters: no escaping in LogsQL
        return []
    rows = stats_query(url, f'source:ci workflow_file:="precommit-check.yml" (kind:run OR kind:job) '
                            f'branch:~"{change_id}$" | fields {CI_FIELDS}', start=around[0] - 3600, end=around[1] + 3 * 3600)
    return check_runs_from(rows)


def check_runs_from(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The precommit-check runs of the collector's rows: each run row's stamps and its job rows, by run id."""
    runs: dict[str, dict[str, Any]] = {}
    for r in rows:
        x = runs.setdefault(str(r.get("run_id")), {"run_id": r.get("run_id"), "jobs": []})
        if r.get("kind") == "run":
            x.update({k: r.get(k) for k in ("path_queue_s", "path_work_s", "wall_s", "start", "run_conclusion")})
            x["start"] = stat_number(r.get("start"))
        elif r.get("kind") == "job":
            x["jobs"].append(r)
    return list(runs.values())


def stats_sent(st: StatsStore, name: str, iid: str):
    return st.meta_get(f"stats:{name}:{iid}") is not None


def stats_pass(clock: TimeSource, store: StatsStore, repo: str | None = None, d: str | None = None, url: str | None = None, out: TextIO | None = None):
    """One pass: the records due (an exit older than STATS_SETTLE, not sent yet), sent; returns how many."""
    target = _stats_target(url)
    if not target:
        return 0
    return StatsPass(clock, store, repo, d, target, out).run()


def _stats_target(url: str | None) -> str | None:
    """The url given, else where the records go (None: nowhere)."""
    return url or stats_url()


class StatsPass:
    """One pass of stats_pass: what is due, each due item's records built (a method per kind) and sent."""

    def __init__(self, clock: Any, st: Any, repo: Any, d: Any, url: Any, out: Any) -> None:
        self.clock, self.st, self.repo, self.url, self.out = clock, st, repo, url, out
        self.t = clock.time()
        since = stat_number(st.meta_get("stats_since"))
        if since is None:
            since = self.t
            st.meta_set("stats_since", since)
        self.since = since
        self.deadline = clock.monotonic() + knob_stats_pass_bound()
        self.entries = {e["id"]: e for e in ChangeRecords(st, d).every()} if d else {}
        self.waits: Any = None
        self.by_sha: dict[Any, Any] = {}
        self.changes: list[Any] = []
        self.builders = {"landing": self.landing, "landing_watch": self.watch, "red": self.red,
                         "condition": self.condition}

    def due(self) -> Any:
        """[(marker name, id, item)], oldest first: the exits settled and the watches, reds and conditions closed."""
        st, t = self.st, self.t
        settle = knob_stats_settle()
        self.changes = st.items("change")
        due = [("landing", it["id"], it) for it in self.changes if is_terminal("change", it["state"])
               and it["entered_at"] <= t - settle and not stats_sent(st, "landing", it["id"])]
        for name, kind, states in (("landing_watch", "watch", ["ok", "red", "unknown"]),
                                   ("red", "red", ["verified", "cleared"]), ("condition", "condition", ["closed"])):
            due += [(name, it["id"], it) for it in st.items(kind, states)
                    if it["entered_at"] <= t - 60 and not stats_sent(st, name, it["id"])]
        return sorted(due, key=lambda x: x[2]["entered_at"])

    def run(self) -> Any:
        """How many records were sent, the gate runs after the due items while the pass has time left."""
        due = self.due()
        cap = int(knob_stats_per_pass())
        sent = self.send_due(due, cap)
        if self.clock.monotonic() <= self.deadline and sent < cap:
            sent += gate_runs_pass(self.st, self.url, self.t, self.since, cap - sent, self.out)
        return sent

    def send_due(self, due: Any, cap: Any) -> Any:
        """The due items' records sent, up to cap and the pass's deadline, none after one that could not be."""
        self.by_sha = {(c["data"] or {}).get("landed_sha"): c["id"] for c in self.changes
                       if (c["data"] or {}).get("landed_sha")}
        sent = 0
        for name, iid, it in due:
            if sent >= cap or self.clock.monotonic() > self.deadline:
                break
            recs = self.builders[name](iid, it)
            if recs is None or not self.send(name, iid, recs):
                break
            sent += len(recs)
        return sent

    def send(self, name: Any, iid: Any, recs: Any) -> Any:
        """Whether the records were posted (and marked sent); a refusal waits for the next pass."""
        try:
            stats_post(self.url, recs)
        except Exception as ex:
            print_error(f"stats: VictoriaLogs at {self.url} refused the records ({str(ex)[:160]}): the next pass sends them")
            return False
        self.st.meta_set(f"stats:{name}:{iid}", self.t)
        stats_echo(recs, self.out)
        return True

    def landing(self, iid: Any, it: Any) -> Any:
        evs = item_events(self.st, "change", iid)
        e = self.entries.get(iid) or {}
        start = stat_number((it["data"] or {}).get("submitted_at")) or it["entered_at"]
        try:
            runs = check_runs_of(self.url, iid, (start, it["entered_at"]))
        except Exception as ex:  # the collector's rows unread: wait for the next pass, never a record without them
            print_error(f"stats: the check runs of {iid} could not be read ({str(ex)[:160]})")
            return None
        return landing_records(it, evs, e, runs, change_paths(self.repo, e, it["data"] or {}), self.since)

    def watch(self, iid: Any, it: Any) -> Any:
        return [watch_record(it, self.by_sha.get(iid), self.since)]

    def red(self, iid: Any, it: Any) -> Any:
        if self.waits is None:
            self.waits = change_waits(self.st, self.changes, self.t)
        evs = item_events(self.st, "red", iid)
        recs = [red_record(it, evs, self.waits, self.since)]
        od = owner_decision_record(it, evs, self.since)
        return recs + [od] if od else recs

    def condition(self, iid: Any, it: Any) -> Any:
        return [condition_record(it, item_events(self.st, "condition", iid), self.since)]


def stats_echo(recs: list[dict[str, Any]], out: TextIO | None = None):
    """A live record on stdout (the reconciler's journal): `agentctl.<name> {json}`; a backfilled one is not."""
    for r in recs:
        if not r.get("backfill"):
            print(f"{r['record']} {json.dumps(r, sort_keys=True)}", file=out or sys.stdout, flush=True)


def _change_waiting_spans(st: Any, c: Any, now: Any) -> Any:
    evs = item_events(st, "change", c["id"])
    if not any(e.get("to_state") == "waiting" for e in evs):
        return []
    spans = state_spans(evs, stat_number((c["data"] or {}).get("submitted_at")) or c["entered_at"])
    return [(c["id"], a, b if b is not None else now) for s, a, b, _e in spans if s == "waiting"]


def change_waits(st: StatsStore, changes: list[Item], now: float):
    """[(change id, entered waiting, left)] over every change item's events."""
    return [w for c in changes for w in _change_waiting_spans(st, c, now)]


class _GatePass:
    """One pass over the gate runs the collector has exported: its time window (the history walk, else the lookback), the
    runs of the window, and the record of one run."""

    def __init__(self, st: Any, url: Any, t: Any, since: Any, out: Any) -> None:
        self.st, self.url, self.t, self.since, self.out = st, url, t, since, out
        frm = stat_number(st.meta_get(STATS_GATE_WALK))
        if frm is None:
            frm = t - STATS_GATE_HISTORY
        self.walking = frm < t - STATS_GATE_LOOKBACK
        self.lo, self.hi = (frm, min(frm + 7 * 86400, t)) if self.walking else (t - STATS_GATE_LOOKBACK, t)

    def runs(self) -> Any:
        """The window's gate runs, oldest first, each named by its gate workflow; None when the gate's workflows or the
        runs could not be read (said on stderr)."""
        try:
            gate_files = {f: w for w, f in gate_flows(STATS_GATE_REPO)}
        except (Exception, SystemExit) as ex:
            print_error(f"stats: the gate's workflows could not be read ({str(ex)[:160]})")
            return None
        files = ", ".join(f'"{f}"' for f in gate_files)  # exact: a phrase filter `workflow:"Main"` also matched
        # bitcashier/core's "Main Pipeline" (2026-11-17, the first backfill)
        try:
            rows = stats_query(self.url, f'source:ci kind:run branch:="main" repo:="{STATS_GATE_REPO}" workflow_file:in({files}) '
                                         f'| fields {CI_FIELDS}, workflow_file', start=self.lo, end=self.hi)
        except Exception as ex:
            print_error(f"stats: the gate runs could not be read ({str(ex)[:160]})")
            return None
        return gate_rows(rows, gate_files)

    def record(self, run: Any, rid: str) -> bool:
        """Posts and notes the record of one run; False (said on stderr) when its jobs or the post failed."""
        try:
            jobs = stats_query(self.url, f'source:ci kind:job run_id:"{run.get("run_id")}" | fields {CI_FIELDS}',
                               start=self.lo - 86400, end=self.hi + 86400)
            rec = gate_run_record(run, jobs_of_attempt(jobs, run), self.t, self.since)
            stats_post(self.url, [rec])
        except Exception as ex:
            print_error(f"stats: gate run {rid} not recorded ({str(ex)[:160]}): the next pass tries again")
            return False
        self.st.meta_set(f"stats:gate_run:{rid}", self.t)
        stats_echo([rec], self.out)
        return True


def jobs_of_attempt(jobs: list[dict[str, Any]], run: dict[str, Any]) -> list[dict[str, Any]]:
    """The jobs of the same attempt as `run` (a row without an attempt is the first)."""
    return [j for j in jobs if str(j.get("run_attempt") or 1) == str(run.get("run_attempt") or 1)]


def gate_rows(rows: list[dict[str, Any]], gate_files: dict[str, str]) -> list[dict[str, Any]]:
    """The collector's gate-workflow rows, each named by its gate workflow (its own name kept as run_name), oldest first."""
    named = [{**r, "run_name": r.get("workflow"), "workflow": gate_files[r["workflow_file"]]} for r in rows
             if r.get("repo") == STATS_GATE_REPO and r.get("workflow_file") in gate_files]
    return sorted(named, key=lambda r: stat_number(r.get("end")) or 0)


def gate_runs_pass(st: StatsStore, url: str, t: float, since: float, cap: int, out: TextIO | None = None):
    """The gate runs the collector has exported (source:ci kind:run on main) and no record names yet: one record each.
    The first passes walk back STATS_GATE_HISTORY in 7-day windows (meta stats_gate_from); then the last 3 days."""
    window = _GatePass(st, url, t, since, out)
    rows = window.runs()
    if rows is None:
        return 0
    n = 0
    for run in rows:
        rid = f"{run.get('run_id')}.{run.get('run_attempt') or 1}"
        if stats_sent(st, "gate_run", rid):
            continue
        if n >= cap:
            return n
        if not window.record(run, rid):
            return n
        n += 1
    if window.walking:
        st.meta_set(STATS_GATE_WALK, window.hi)
    return n


def maybe_stats_pass(repo: str | None, d: str, clock: TimeSource, st: StatsStore):
    """The reconciler's step: a pass every STATS_EVERY s when there is a store to write to."""
    if not stats_url():
        return 0
    if clock.time() - float(st.meta_get("stats_at") or 0) < knob_stats_every():
        return 0
    st.meta_set("stats_at", clock.time())
    n = stats_pass(clock, st, repo, d)
    if n:
        wlog(d, f"tick: stats: {n} record(s) sent to VictoriaLogs", clock.time())
    return n
