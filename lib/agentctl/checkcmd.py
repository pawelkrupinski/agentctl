# agentctl, part `checkcmd`: `agentctl analyze --type check` -- sync the check history from GitHub and the laptop's precheck logs into the check log, then show its statistics
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
#
# COMPLETE FROM (what each source holds, read 2026-12-03): GitHub's runs and jobs of precommit-check.yml, identity-takes.yml,
# main.yml and identity-model-convergence.yml for as long as GitHub keeps them (`--backfill-days N` reaches back; a run's
# log, which names the pre-push step that refused, is kept 90 days, a job's record longer); the laptop's precheck logs
# (<state root>/land-precheck, the newest 50, and the session scratchpads' that survive) for what the prune left; every
# precheck from the day the recorder shipped is recorded as it ends (landprecheck.py), whatever the prune does.

import argparse
import re
from typing import Any, Callable, Optional
from agentctl.checkrecord import CheckRec, drift_records, precheck_records
from agentctl.checklog import CheckLog, FileCheckLog, read_texts
from agentctl.core import host_role, print_error
from agentctl.checksync import CheckRunSource, check_sync
from agentctl.checkview import render_check_json, render_check_text, render_check_tsv, check_report
from agentctl.paths import state_root, scratch

CHECK_PRECHECK_LOG = re.compile(r"^(?:agentctl-precheck-)?(\d{8}-\d{6}-.+?)(?:\.precheck)?\.(?:log|out)$")


def precheck_log_records(dirs: list[str], host: str) -> list[CheckRec]:
    """The records of every precheck log under `dirs`, each ending at its file's mtime; the same entry in two places is
    one (the records' keys)."""
    return texts_records(read_texts(dirs, CHECK_PRECHECK_LOG), host)


def texts_records(texts: list[tuple[str, str, float]], host: str) -> list[CheckRec]:
    """The records of (entry, precheck output, end) texts."""
    return [r for eid, text, end in texts for r in precheck_records(eid, text, end, host)]


def precheck_recorder(log: CheckLog, host: str) -> Callable[[str, str, float, str], Any]:
    """What landprecheck calls when a precheck ends (entry, its output, the end, the head): the steps appended to `log`."""
    return lambda eid, out, end, head: log.append(precheck_records(eid, out, end, host, head))


def local_precheck_recorder() -> Callable[[str, str, float, str], Any]:
    """precheck_recorder over this host's check log (the composition root's)."""
    return precheck_recorder(FileCheckLog(), host_role())


def _synced(a: argparse.Namespace, t: float, log: CheckLog, source: CheckRunSource, pause: Callable[[float], Any],
            host: str, precheck_dirs: Optional[list[str]]) -> str:
    """Take the precheck logs and GitHub's runs of the window into the log (`--sync-days` back, else `--since`); its line."""
    window = t - 86400.0 * a.backfill_days if a.backfill_days else t - (a.since or 7 * 86400.0)
    log.append(precheck_log_records(state_dirs() if precheck_dirs is None else precheck_dirs, host))
    said = check_sync(source, log, window, pause)
    return (f"sync: {said['runs']} run(s) read, {said['new']} new record(s)"
            + (f", {said['pending']} run(s) left: run again to go on" if said["pending"] else ""))


def state_dirs() -> list[str]:
    return [state_root("land-precheck"), state_root(), scratch()]


def cmd_check_analyze(a: argparse.Namespace, now: Callable[[], float], log: CheckLog, source: CheckRunSource,
                      pause: Callable[[float], Any], host: str, say: Callable[[str], Any] = print,
                      precheck_dirs: Optional[list[str]] = None, extra: Callable[[], list[CheckRec]] = list) -> int:
    """sync (unless --no-sync), then the report of `--since` as text, --tsv or --json. `extra`: records the log does not
    hold (the store's batch drift checks), read once and added to the view only."""
    t = now()
    if not a.no_sync:
        say(_synced(a, t, log, source, pause, host, precheck_dirs))
    rep = check_report([*log.read(0.0), *extra()], t - a.since if a.since else 0.0, steps=a.steps)
    say(render_check_json(rep) if a.json else render_check_tsv(rep).rstrip("\n") if a.tsv else render_check_text(rep))
    return 0


def batch_drift_records(store: Any) -> list[CheckRec]:
    """The batch drift checks the store's batch items hold (`drift_checks`), as records; none when the store has none
    of them (an older one) or cannot be read."""
    try:
        batches = store.items("batch")
    except Exception as e:  # a store down must not take the GitHub-derived statistics with it
        print_error(f"the batch drift checks could not be read from the store ({e})")
        return []
    return [r for b in batches for r in drift_records(b["id"], (b.get("data") or {}).get("drift_checks") or [])]
