# agentctl, part `conditions`: THE CONDITION MACHINE: a non-green condition opened with the probe that closes it, rechecked with backoff, escalated, closed with its recovery actions; the ConditionRegistry cli builds, and the world probes
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.answer import Answer, CannotTell
from agentctl.conditionregistry import (
    Check, ConditionBypass, ConditionRegistry, PROBE_EVERY, RECOVER_ACTION_NAMES, probe_kind)
from agentctl.statefile import read_record
from agentctl.statemachines import StaleVersion, TerminalState
from agentctl.timefmt import iso_at
from agentctl.blameknobs import knob_condition_pending_lapse, knob_unknown_grace
from agentctl.core import SHORT, git, host_role, print_error, remote
from agentctl.repos import movies_repo_path
from agentctl.gating import mark_gate_dirty
from agentctl.cistate import ci_state_load
from agentctl.ports import InboxSink, MetaItemStore
import json
import os
import re
from typing import Any, Callable
import urllib.error
import urllib.request


class ProbeResult:
    """What one probe said: ok YES (passes), NO (fails) or UNKNOWN (cannot tell: stays open). Made by run_probe only."""
    __slots__ = ("kind", "args", "ok", "detail")

    def __init__(self, kind: str, args: dict[str, Any], ok: Answer, detail: str, _made_by_run_probe: object = None) -> None:
        if _made_by_run_probe is not _RUN_PROBE_TOKEN:
            raise ConditionBypass("a ProbeResult is made by run_probe only: the check that opens is the check that closes")
        self.kind, self.args, self.ok, self.detail = kind, dict(args), ok, str(detail)[:300]

    def last_result(self) -> dict[str, Any]:
        """The result as a condition item stores it: `ok` true, false or null (cannot tell), the item's wire format."""
        return {"ok": {Answer.YES: True, Answer.NO: False, Answer.UNKNOWN: None}[self.ok], "detail": self.detail}


_RUN_PROBE_TOKEN = object()


def probe_words(kind: Any, a: Any) -> Any:
    """A probe in a person's words: the status line's `auto-clears when <this>`."""
    return {"disk_free": lambda: f"{a.get('min_gb')} GB are free again",
            "run_queue": lambda: f"the 5-min run queue is under {a.get('factor')}x the cores",
            "quota_reset": lambda: f"the quota resets and {a.get('workflow')}'s {a.get('job')} passes",
            "workflow_green": lambda: f"{a.get('workflow')} is green", "http": lambda: f"{a.get('url')} answers",
            "tcp": lambda: f"{a.get('host')}:{a.get('port')} accepts",
            "route": lambda: "the network is back", "tunnel": lambda: "the tunnel answers",
            "gate_read": lambda: "the gate is read", "token": lambda: "the processor holds a token",
            "git_fetch": lambda: f"git can read {remote()}/main", "push_credential": lambda: "a push succeeds again",
            "invariant": lambda: f"invariant {a.get('id')} holds", "waiting_ok": lambda: "a waiting round completes",
            "orphan_landed": lambda: "its commits are on main or somebody works in it",
            "change_source": lambda: f"change {a.get('id')} closes or is queued again",
            "clone_health": lambda: f"{a.get('repo')} verifies and fetches {remote()}/main",
            "infra_requeue": lambda: f"queue entry {a.get('eid')} gets past {a.get('reason')}",
            "runner_infra": lambda: f"{a.get('runner')} has had no infra failure for a while",
            "queue_moving": lambda: "a change moves again (or none is open)",
            "fixer_crash_loop": lambda: f"{a.get('subject')} clears, a launch of its fixer lives, or agentctl's code changes",
            "vendor_drift": lambda: "every vendored copy equals the movies checkout's file (vendor.py sync)",
            "exception_reviewed": lambda: f"review {a.get('review')} has a verdict on every commit (`agentctl exception verdict`)",
            "exception_reworked": lambda: f"rework {a.get('rework')} is re-landed (`Rework-Of:`) or acknowledged",
            "red_read": lambda: f"ci-runner reads {', '.join(a.get('repos') or [])} (the agentctl-reader App)",
            "red_newer_verdict": lambda: f"a newer {a.get('workflow')} run than #{a.get('run')} no longer fails this way"}.get(kind, lambda: kind)()


def run_probe(check: Check, args: dict[str, Any] | None = None) -> ProbeResult:
    """Run the probe check (a probe_<kind> function, or a partial of one) on args: the ONE way to a ProbeResult. A probe
    returns (passes, detail) and raises CannotTell(detail) when it cannot read what it judges; any other error it raises
    is UNKNOWN too."""
    kind = probe_kind(check)
    args = dict(args or {})
    try:
        ok, detail = check(args)
        if ok is None:
            raise TypeError("a probe returns True or False; what it cannot read it raises as CannotTell")
        answer = Answer.of(bool(ok))  # never a falsy number (2026-11-16: W1's `x or (0.0 and y)` was 0.0 on a green main: neither NO, so the watchdog never refreshed its condition, nor YES, so nothing closed it)
    except CannotTell as e:
        answer, detail = Answer.UNKNOWN, str(e)
    except (Exception, SystemExit) as e:
        answer, detail = Answer.UNKNOWN, f"probe error: {str(e)[:160]}"
    return ProbeResult(kind, args, answer, detail, _made_by_run_probe=_RUN_PROBE_TOKEN)


# -- the world probes, which the modules opening their conditions import: (ok, detail) for their args. Background-safe:
# no `secrets`, bounded, never raising (run_probe catches).
def probe_workflow_green(a: dict[str, Any], now: Callable[[], float]) -> tuple[bool, str]:
    """The newest decided run of workflow a['workflow'] on main is green (the CI-state snapshot's `latest`)."""
    return workflow_verdict(ci_state_load(a.get("repo") or SHORT["movies"], now()), a["workflow"])


def workflow_verdict(snap: dict[str, Any] | None, workflow: str) -> tuple[bool, str]:
    """Whether the snapshot's newest decided run of `workflow` is green, and its line; CannotTell without a snapshot or a run."""
    if not snap:
        raise CannotTell("no fresh CI-state snapshot")
    last = (snap.get("latest") or {}).get(workflow)
    if not last:
        raise CannotTell(f"no decided run of {workflow} on main in the snapshot")
    return last.get("conclusion") == "success", f"{workflow} #{last.get('number')} {last.get('conclusion')}"


def probe_http(a: dict[str, Any]) -> tuple[bool, str]:
    lo, hi = a.get("expect") or (200, 499)
    try:
        req = urllib.request.Request(a["url"], method=a.get("method") or "GET")
        with urllib.request.urlopen(req, timeout=float(a.get("timeout") or 10)) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:
        return False, f"{a['url']}: {str(e)[:120]}"
    return lo <= code <= hi, f"{a['url']}: HTTP {code}"


def probe_tcp(a: dict[str, Any]) -> tuple[bool, str]:
    import socket
    try:
        with socket.create_connection((a["host"], int(a["port"])), timeout=float(a.get("timeout") or 5)):
            return True, f"{a['host']}:{a['port']} accepts"
    except OSError as e:
        return False, f"{a['host']}:{a['port']}: {e}"


def probe_gate_read(a: dict[str, Any], now: Callable[[], float]) -> tuple[bool, str]:
    """The gate was read (a CI-state snapshot written) after the condition opened."""
    snap = ci_state_load(a.get("repo") or SHORT["movies"], now())
    at = float((snap or {}).get("at") or 0)
    return at > float(a.get("since") or 0), (f"gate read at {iso_at(at)}" if at else "no fresh CI-state snapshot")


def probe_git_fetch(a: dict[str, Any]) -> tuple[bool, str]:
    """The remote's main can be read over git (what a land's `git fetch` needs)."""
    repo = a.get("repo") or movies_repo_path()
    try:  # core.git: no prompt, a bounded ssh, a timeout read as exit 124
        r = git(repo, "ls-remote", "--heads", remote(), "main", check=False, timeout=60)
    except OSError as e:
        return False, f"git ls-remote {remote()}: {str(e)[:120]}"
    return ls_remote_verdict(r.returncode, r.stdout, r.stderr, remote())


def ls_remote_verdict(returncode: int, stdout: str, stderr: str, remote_name: str) -> tuple[bool, str]:
    """Whether `git ls-remote --heads <remote> main` listed main, and its line (the stderr's tail on a failure)."""
    return returncode == 0 and "refs/heads/main" in stdout, f"git ls-remote {remote_name} main: exit {returncode} " \
        + (stderr.strip()[-120:] if returncode else "ok")


def probe_waiting_ok(a: dict[str, Any]) -> tuple[bool, str]:
    """A waiting round completed after the condition opened."""
    return waiting_verdict(read_record(os.path.join(a["d"], "round-ok.json")), a.get("since"))


def waiting_verdict(record: dict[str, Any] | None, since: float | None) -> tuple[bool, str]:
    """Whether the last good waiting round (the record's `at`) is after `since`, and its line."""
    at = float((record or {}).get("at") or 0)
    return at > float(since or 0), f"last good round {iso_at(at)}" if at else "no good round yet"


def condition_key(kind: Any, probe: Any) -> str:
    return re.sub(r"[^\w.-]+", "_", f"{kind}-{probe.kind}-" + "-".join(f"{v}" for _k, v in sorted(probe.args.items())
                                                                           if _k != "since"))[:150]


def condition_item_of(store: Any, key: Any) -> Any:
    """The open condition item for key, or None."""
    for it in store.items("condition", ["open"]):
        if it["data"].get("key") == key:
            return it
    return None


def condition_dict(it: Any) -> Any:
    return {**it["data"], "id": it["id"], "version": it["version"], "deadline": it["deadline"], "level": it["level"]}


def condition_grace(kind: Any) -> Any:
    return knob_unknown_grace() if kind == "UNKNOWN" else 0


def condition_pending(st: Any, key: Any, grace: Any, t: Any) -> Any:
    """True while key's failure is younger than grace (THE BLIP rule above): the sighting is marked, nothing opens."""
    return grace > 0 and _mark_sighting(st, key, grace, t)


def _mark_sighting(st: MetaItemStore, key: str, grace: float, t: float) -> bool:
    """Mark key's failure sighted at t in the store; whether it is still younger than grace. A mark that cannot be kept: not pending."""
    mk = f"condition_pending:{key}"
    try:
        mark, pending = pending_mark(st.meta_get(mk), t, grace, knob_condition_pending_lapse())
        st.meta_set(mk, mark)
        return pending
    except (Exception, SystemExit) as e:
        print_error(f"condition {key}: its pending mark could not be kept ({str(e)[:120]}): opened at once")
        return False


def pending_mark(raw: str | None, t: float, grace: float, lapse: float) -> tuple[str, bool]:
    """(the pending mark to store, whether the failure is still pending) for the stored mark `raw` (JSON, or none), seen at t: a
    mark older than `lapse` since it was last seen starts afresh; the failure is pending while its first sighting is younger
    than grace (the mark then keeps first and last), and the mark is cleared (empty) once it is not."""
    p = json.loads(raw or "null") or {}
    if not p or t - float(p.get("last") or 0) > lapse:
        p = {"first": t}
    if t - float(p["first"]) < grace:
        return json.dumps({"first": p["first"], "last": t}), True
    return "", False


def _opened_text(text: Any, effect: Any, cur: Any, write_entry: bool, command: str, exit_code: int, cwd: Any, tail: Any,
                 key: str, inbox: InboxSink) -> Any:
    """The condition's effect run and its text made (inbox.opening() held, so the inbox writes of an opening are allowed), and its one
    inbox entry per spell written. (the effect's dict, the text, the inbox entry ids)"""
    with inbox.opening():
        extra = (effect() if effect else None) or {}
        text = text(extra) if callable(text) else text
        ids = []
        if write_entry and not cur:
            eid = inbox.write(command, text, [text], list(tail), exit_code, cwd=cwd, item=f"condition:{key}")
            ids = [eid] if eid else []
    return extra, text, ids


def _refreshed(st: Any, cur: Any, probe: Any, new: Any, text: Any, t: Any) -> Any:
    """A condition still open: re-described too, so its escalations say what is wrong NOW, not at its opening."""
    d = cur["data"]
    acts = list(d.get("on_recover") or []) + [x for x in new if x not in (d.get("on_recover") or [])]
    st.update_item("condition", cur["id"], cur["version"], {"on_recover": acts, "last_checked": t, "text": text,
                                                             "last_result": probe.last_result()})
    return condition_dict(st.item("condition", cur["id"]))


def _put_condition(st: Any, key: str, kind: str, text: Any, probe: Any, new: Any, ids: Any, command: str, cwd: Any, t: Any) -> Any:
    """A new condition item (an earlier spell is closed: its id is the next free one)."""
    iid, n = key, 1
    while st.item("condition", iid) is not None:
        n += 1
        iid = f"{key}.{n}"
    data = {"key": key, "kind": kind, "text": text, "probe": {"kind": probe.kind, "args": probe.args},
            "until": probe_words(probe.kind, probe.args), "on_recover": new, "opened": iso_at(t), "opened_at": t,
            "inbox": ids, "last_checked": t, "last_result": probe.last_result(), "fails": 0,
            "next_check": t + PROBE_EVERY.get(probe.kind, 60), "command": command, "cwd": cwd, "host": host_role()}
    return condition_dict(st.put_item("condition", iid, "open", data))


def _require_recovery(kind: str, probe: Any, on_recover: Any) -> None:
    """No condition without the probe that closes it and recovery actions that exist."""
    if not isinstance(probe, ProbeResult):
        raise ConditionBypass(f"open_condition({kind!r}) without a ProbeResult: no condition without its recovery probe")
    for name, _a in on_recover:
        if name not in RECOVER_ACTION_NAMES:
            raise ConditionBypass(f"unknown on_recover action {name!r}")


def open_condition(kind: str, text: str, probe: Any, on_recover: Any, key: str | None = None, write_entry: bool = True,
                   command: str = "recover", exit_code: int = 1, cwd: str | None = None, tail: Any = (), effect: Any = None,
                   *, store: Any, inbox: InboxSink, grace: float | None = None) -> Any:
    """Open (or refresh) a non-green condition: an item of the "condition" machine. probe: the FAILED ProbeResult of the
    check that found it (required: the same probe, passing, closes it); on_recover: [(action, args)] from
    RECOVER_ACTION_NAMES. effect: a callable run inside; its dict result is merged into every on_recover args. Writes ONE
    inbox entry (text) per spell. Returns the condition, or None when the probe passes now (nothing is wrong) or the
    failure is still inside its kind's grace (grace: seconds, None for the kind's: THE BLIP rule above). Its time is
    the store's clock."""
    _require_recovery(kind, probe, on_recover)
    if probe.ok is Answer.YES:
        return None
    st = store
    key = key or condition_key(kind, probe)
    cur = condition_item_of(st, key)
    if _inside_grace(st, cur, key, kind, grace):
        return None
    extra, text, ids = _opened_text(text, effect, cur, write_entry, command, exit_code, cwd, tail, key, inbox)
    t = st.clock()
    new = [[n, {**x, **extra}] for n, x in on_recover]
    if cur:
        return _refreshed(st, cur, probe, new, text, t)
    return _put_condition(st, key, kind, text, probe, new, ids, command, cwd, t)


def _inside_grace(st: MetaItemStore, cur: dict[str, Any] | None, key: str, kind: str, grace: float | None) -> bool:
    """Whether a failure with no open condition yet is still inside its grace (`grace`, or its kind's): its sighting is marked."""
    kind_grace = condition_grace(kind)
    return not cur and condition_pending(st, key, kind_grace if grace is None else grace, st.clock())


def open_conditions(store: Any) -> Any:
    """The open conditions, as dicts (key, kind, text, probe, on_recover, inbox, ... plus id and version)."""
    return [condition_dict(it) for it in store.items("condition", ["open"])]


def _close_result(cond: Any, result: Any) -> Any:
    """The probe's result; a reason string (a manual close) made one that says so."""
    if isinstance(result, str):
        return ProbeResult(cond["probe"]["kind"], cond["probe"]["args"], Answer.YES,
                           result if result.startswith("INVALID:") else f"closed by hand: {result}",
                           _made_by_run_probe=_RUN_PROBE_TOKEN)
    return result


def _recovery_done(cond: Any, it: Any, st: Any, registry: ConditionRegistry) -> list[str]:
    """The condition's on_recover actions run, each failure said; what they say they did."""
    did = []
    for name, a in it["data"].get("on_recover") or []:
        try:
            w = registry.actions[name](cond, a, st)
            if w:
                did.append(w)
        except (Exception, SystemExit) as e:
            did.append(f"{name} failed: {str(e)[:120]}")
    return did


def _closed_line(cond: Any, result: Any, reason: str, manual: bool, did: list[str]) -> str:
    """The one RECOVERED (or, closed by hand, CLOSED) note."""
    text = cond.get("text", "")[:200]
    if not manual:
        return f"RECOVERED: {cond.get('until')} ({result.detail}): {text}" + (f"; {'; '.join(did)}" if did else "")
    if reason.startswith("INVALID:"):
        return f"CLOSED (unjustified): {reason[len('INVALID: '):]}: {text}"
    return f"CLOSED: {reason[len('closed by hand: '):]}: {text}"


def close_condition(cond: Any, result: Any, store: Any, registry: ConditionRegistry, inbox: InboxSink) -> Any:
    """The probe passed (result: its ProbeResult, or a reason string for a manual close): the item moves to closed (a
    compare-and-set: one closer), its inbox entries are acked, its on_recover actions run, one RECOVERED note."""
    st = store
    now = st.clock()
    result = _close_result(cond, result)
    it = st.item("condition", cond["id"])
    if not it or it["state"] != "open":
        return None
    manual = str(result.detail).startswith(("INVALID:", "closed by hand:"))
    reason = str(result.detail)
    try:
        st.transition("condition", it["id"], "closed", it["version"],
                      data={"closed": iso_at(now), "closed_by": reason},
                      event={"cause": "probe", "text": f"{cond.get('kind')} closed: {reason[:200]}", "refs": {"key": cond.get("key")}})
    except (StaleVersion, TerminalState):
        return None  # another closer won
    inbox.ack(it["data"].get("inbox"))
    did = _recovery_done(cond, it, st, registry)
    mark_gate_dirty()
    line = _closed_line(cond, result, reason, manual, did)
    print_error(line)
    inbox.write("recover", line, [line], [], 0)
    return line


def probed_here(c: Any) -> Any:
    """A condition's probe runs on the host role that opened it (its `host`; before it was recorded: the server's):
    the laptop's watchdog, tunnel or token conditions read the laptop -- on ci-runner a W5 probe found no plist and
    closed, `route -n get default` never answered, and the laptop's inbox entries were acked in the server's."""
    return probes_on(c["probe"]["kind"], c.get("host", "server"), host_role())


def probes_on(kind: str, opened_on: str, here: str) -> bool:
    """Whether the host role `here` probes a condition of probe `kind` opened on role `opened_on`: the role that opened it, and
    the laptop (`sync`) also a token condition (the processor's socket is the laptop's: a token condition the server opened
    stayed open for good on 2026-11-02, ci-runner has no socket)."""
    return (kind == "token" and here == "sync") or opened_on == here


def recovery_recheck(kind: str, store: Any, registry: ConditionRegistry, inbox: InboxSink) -> None:
    """An event that may have cleared conditions of probe `kind`: probe those now."""
    try:
        for c in open_conditions(store):
            if c["probe"]["kind"] == kind and probed_here(c):
                r = run_probe(registry.check(kind), c["probe"]["args"])
                if r.ok is Answer.YES:
                    close_condition(c, r, store, registry, inbox)
    except (Exception, SystemExit) as e:
        print_error(f"recover: recheck of {kind} failed ({str(e)[:120]})")


# ---------------------------------------------------------------- recovery: every non-green condition clears itself
# The owner (2026-10-28): "make this self-recover", "i want a general solution. recovery mechanism", "the way it got
# red / blocked i want it to go green as well", "structural". ONE registry, one JSON per open CONDITION in
# recovery_dir(). Every non-green state the status line or the inbox shows -- an escalation-kind inbox entry
# (CONDITION_KINDS: RED UNCLAIMED / BUDGET / ESCALATE, RED BLOCKED ON OWNER, STALLED, UNKNOWN, NETWORK), an owner block
# (`red block`), the gate UNREAD, an infra NOT LANDED -- is opened by open_condition(kind, text, probe, on_recover) and
# ONLY there: the inbox writer refuses those kinds anywhere else (ConditionBypass), a blocked claim cannot be written outside
# it, and test_recovery's lint fails on a bypass in the source.
# THE RULE: the probe is the check that found the problem -- a FAILED ProbeResult, which only run_probe makes -- so the
# check that turned it red is the check that turns it green. The duties thread re-runs each open condition's probe
# (recovery_tick; per-condition backoff; never `secrets`). When it passes the condition closes itself: its inbox entries
# are acked, the gate is marked dirty, the status line refreshes, its on_recover actions run (release a block and
# dispatch the red's workflow to verify it, kick the tunnel, land a change again), and one RECOVERED note is written.
# Nobody acks a solved problem. `agentctl recover status` lists the open conditions.
CONDITION_KINDS = ("INVARIANT", "UNLANDED_ORPHAN", "STALLED", "UNKNOWN", "NETWORK")


class ConditionGuard:
    """The inbox writer with the condition rule in front of it: a final, standing entry of a CONDITION_KINDS kind is
    written only inside `opening()` (open_condition's; ConditionBypass otherwise: it would have no probe to clear it). A
    reply, a command's own verdict to its caller, is no standing condition. The depth of the openings under way is the
    guard's own, so it is the writer's it guards and no other's."""

    def __init__(self, writer: Callable[[dict[str, Any]], Any]) -> None:
        self.writer = writer
        self.depth = 0  # > 0 inside open_condition: the one place a condition-kind inbox entry or a block may be written

    def __call__(self, rec: dict[str, Any]) -> Any:
        if rec.get("final") and not rec.get("reply") and not self.depth and rec.get("kind") in CONDITION_KINDS:
            raise ConditionBypass(f"a {rec['kind']} inbox entry outside open_condition: {str(rec.get('verdict'))[:160]}")
        return self.writer(rec)

    def opening(self) -> "Opening":
        """Inside open_condition: its condition-kind entries are allowed (`with guard.opening():`)."""
        return Opening(self)


class Opening:
    """One `with guard.opening():` block: the guard's depth is up inside it, back down however it ends."""

    def __init__(self, guard: ConditionGuard) -> None:
        self.guard = guard

    def __enter__(self) -> None:
        self.guard.depth += 1

    def __exit__(self, *exc: object) -> None:
        self.guard.depth -= 1


def condition_guarded(writer: Callable[[dict[str, Any]], Any]) -> ConditionGuard:
    """The inbox writer with the condition rule in front of it (ConditionGuard)."""
    return ConditionGuard(writer)
