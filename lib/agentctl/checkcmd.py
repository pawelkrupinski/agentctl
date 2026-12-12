# agentctl, part `checkcmd`: `agentctl analyze --type check|precheck` -- sync the check history from GitHub and the laptop's precheck logs into the check log, then show its statistics or, with --verdict, which checks find bugs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# COMPLETE FROM (what each source holds, read 2026-12-03): GitHub's runs and jobs of precommit-check.yml, identity-takes.yml,
# main.yml and identity-model-convergence.yml for as long as GitHub keeps them (`--sync-days N` reaches back; a run's
# log, which names the pre-push step that refused, is kept 90 days, a job's record longer); the laptop's precheck logs
# (<state root>/land-precheck, the newest 50, and the session scratchpads' that survive) for what the prune left; every
# precheck from the day the recorder shipped is recorded as it ends (landprecheck.py), whatever the prune does.

import argparse
from typing import Any, Callable, Optional
from agentctl.checkevents import CHECK_RECORDS, InMemoryLogStore, InMemoryShippedKeys, LogStore, ShipLag, ShippedKeys, check_event, event_record, ship
from agentctl.checkinputs import precheck_log_records
from agentctl.checklog import CheckLog
from agentctl.checkrecord import CheckRec
from agentctl.checksync import CheckRunSource, check_sync
from agentctl.checkverdict import render_verdict, verdict
from agentctl.checkview import check_report, render_check_json, render_check_text, render_check_tsv, render_steps_text, step_report
from agentctl.paths import scratch, state_root


def state_dirs() -> list[str]:
    return [state_root("land-precheck"), state_root(), scratch()]


def no_derived(log: CheckLog, now: float) -> None:
    """No derived records (a dry run, a test)."""


def _synced(a: argparse.Namespace, t: float, log: CheckLog, source: CheckRunSource, pause: Callable[[float], Any],
            host: str, precheck_dirs: Optional[list[str]], derived: Callable[[CheckLog, float], Any]) -> str:
    """Take the precheck logs and GitHub's runs of the window into the log (`--sync-days` back, else `--since`) and record the
    derived records now known (`derived`: checkderived.py); its line."""
    window = t - 86400.0 * a.backfill_days if a.backfill_days else t - (a.since or 7 * 86400.0)
    log.append(precheck_log_records(state_dirs() if precheck_dirs is None else precheck_dirs, host))
    said = check_sync(source, log, window, pause)
    derived(log, t)
    return (f"sync: {said['runs']} run(s) read, {said['new']} new record(s)"
            + (f", {said['pending']} run(s) left: run again to go on" if said["pending"] else ""))


def _steps_shown(a: argparse.Namespace, since: float, records: list[CheckRec]) -> str:
    """`--type precheck`: the fast precheck's steps."""
    steps = step_report(records, since, "precheck")
    return render_check_json(steps) if a.json else render_steps_text("precheck steps", steps)


def _checks_shown(a: argparse.Namespace, since: float, records: list[CheckRec]) -> str:
    """The per-check statistics as JSON, TSV or text (the text ends with the hook's steps)."""
    rep = check_report(records, since, steps=a.steps)
    if a.json or a.tsv:
        return render_check_json(rep) if a.json else render_check_tsv(rep).rstrip("\n")
    return "\n".join([render_check_text(rep), "", render_steps_text("hook steps", step_report(records, since, "hook"))])


def _shown(a: argparse.Namespace, t: float, records: list[CheckRec]) -> str:
    """The view asked for: the verdict table (--verdict), the precheck's steps or the per-check statistics."""
    since = t - a.since if a.since else 0.0
    if a.verdict:
        rep = verdict(records, since, t)
        return render_check_json(rep) if a.json else render_verdict(rep)
    return (_steps_shown if getattr(a, "type", "check") == "precheck" else _checks_shown)(a, since, records)


def _records(a: argparse.Namespace, log: CheckLog, store: LogStore, say: Callable[[str], Any]) -> list[CheckRec]:
    """The records to show: the stored events (the same lines the dashboard counts) when the store is reachable and holds
    some (`--source auto|logs`), else the local log -- the write buffer, which holds every record the store does."""
    if a.source != "local" and store.available():
        try:
            lines = store.events(CHECK_RECORDS, 0.0)
        except Exception as e:  # the local log answers instead, told
            say(f"source: VictoriaLogs could not be read ({str(e)[:120]}): the local check log")
            return log.read(0.0)
        if lines:
            say(f"source: VictoriaLogs ({len(lines)} events)")
            return [event_record(x) for x in lines]
    say("source: the local check log" + ("" if a.source == "local" else " (VictoriaLogs out of reach or empty)"))
    return log.read(0.0)


def cmd_check_analyze(a: argparse.Namespace, now: Callable[[], float], log: CheckLog, source: CheckRunSource,
                      pause: Callable[[float], Any], host: str, say: Callable[[str], Any] = print,
                      precheck_dirs: Optional[list[str]] = None, store: LogStore = InMemoryLogStore(up=False),
                      shipped: ShippedKeys = InMemoryShippedKeys(), lag: Optional[ShipLag] = None, extra_events: Callable[[], list[dict[str, Any]]] = list,
                      derived: Callable[[CheckLog, float], Any] = no_derived) -> int:
    """sync (unless --no-sync), ship what the store lacks, then the view of `--since`."""
    t = now()
    if not a.no_sync:
        say(_synced(a, t, log, source, pause, host, precheck_dirs, derived))
    sent = ship([check_event(r) for r in log.read(0.0)] + extra_events(), store, shipped, lag=lag, now=t)
    say(f"shipped: {sent['shipped']} event(s) to VictoriaLogs, {sent['pending']} waiting for it")
    say(_shown(a, t, _records(a, log, store, say)))
    return 0
