# agentctl, part `checkcmd`: `agentctl analyze --type check` -- sync the check history from GitHub and the laptop's precheck logs into the check log, then show its statistics or, with --verdict, which checks find bugs
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# COMPLETE FROM (what each source holds, read 2026-12-03): GitHub's runs and jobs of precommit-check.yml, identity-takes.yml,
# main.yml and identity-model-convergence.yml for as long as GitHub keeps them (`--sync-days N` reaches back; a run's
# log, which names the pre-push step that refused, is kept 90 days, a job's record longer); the laptop's precheck logs
# (<state root>/land-precheck, the newest 50, and the session scratchpads' that survive) for what the prune left; every
# precheck from the day the recorder shipped is recorded as it ends (landprecheck.py), whatever the prune does.

import argparse
from typing import Any, Callable, Optional
from agentctl.checkevents import CheckEventSink, NoCheckEvents
from agentctl.checkfollowup import followup_sync
from agentctl.checkinputs import precheck_log_records
from agentctl.checklog import CheckLog
from agentctl.checkrecord import CheckRec
from agentctl.checksync import CHECK_REPO, CheckRunSource, check_sync
from agentctl.checkverdict import render_verdict, verdict
from agentctl.checkview import check_report, render_check_json, render_check_text, render_check_tsv
from agentctl.paths import scratch, state_root


def state_dirs() -> list[str]:
    return [state_root("land-precheck"), state_root(), scratch()]


def _synced(a: argparse.Namespace, t: float, log: CheckLog, source: CheckRunSource, pause: Callable[[float], Any],
            host: str, precheck_dirs: Optional[list[str]], sink: CheckEventSink) -> str:
    """Take the precheck logs and GitHub's runs of the window into the log (`--sync-days` back, else `--since`) and record the
    follow-ups of the refusals now known (checkfollowup.py); its line."""
    window = t - 86400.0 * a.backfill_days if a.backfill_days else t - (a.since or 7 * 86400.0)
    log.append(precheck_log_records(state_dirs() if precheck_dirs is None else precheck_dirs, host))
    said = check_sync(source, log, window, pause, sink)
    sink.emit(followup_sync(log, t, lambda base, head: source.changed_paths(CHECK_REPO, base, head)))
    return (f"sync: {said['runs']} run(s) read, {said['new']} new record(s)"
            + (f", {said['pending']} run(s) left: run again to go on" if said["pending"] else ""))


def _shown(a: argparse.Namespace, t: float, records: list[CheckRec]) -> str:
    """The view asked for: the verdict table (--verdict) or the per-check statistics, as text, TSV or JSON."""
    since = t - a.since if a.since else 0.0
    if a.verdict:
        rep = verdict(records, since, t)
        return render_check_json(rep) if a.json else render_verdict(rep)
    rep = check_report(records, since, steps=a.steps)
    return render_check_json(rep) if a.json else render_check_tsv(rep).rstrip("\n") if a.tsv else render_check_text(rep)


def cmd_check_analyze(a: argparse.Namespace, now: Callable[[], float], log: CheckLog, source: CheckRunSource,
                      pause: Callable[[float], Any], host: str, say: Callable[[str], Any] = print,
                      precheck_dirs: Optional[list[str]] = None, sink: CheckEventSink = NoCheckEvents()) -> int:
    """sync (unless --no-sync), then the view of `--since`."""
    t = now()
    if not a.no_sync:
        say(_synced(a, t, log, source, pause, host, precheck_dirs, sink))
    say(_shown(a, t, log.read(0.0)))
    return 0
