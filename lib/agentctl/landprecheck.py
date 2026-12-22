# agentctl, part `landprecheck`: the fast precheck of a queued change, in the detached process or the foreground
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import glob
import os
from typing import Any, Callable
from agentctl.statemachines import StaleVersion, update_fresh
from agentctl.core import git, print_error
from agentctl.paths import scratch, state_root
from agentctl.hookoutput import precheck_reason
from agentctl.landrun import run_watched
from agentctl.queuefollow import FAST_PRECHECK, FAST_PRECHECK_BOUND, note_precheck
from agentctl.queuecommand import queue_command
from agentctl.ports import InboxSink, ItemStore, LeaseSet, RunsReader, TimeSource


LOG_KEEP = 50  # the newest precheck logs kept under <state root>/land-precheck
INBOX_TRIES = 3


def surplus_logs(mtimes: dict[str, float], keep: int) -> list[str]:
    """The logs past the newest `keep` (name -> mtime)."""
    return sorted(mtimes, key=lambda n: mtimes[n], reverse=True)[keep:]


def _prune_logs(logs: str) -> None:
    paths = glob.glob(os.path.join(glob.escape(logs), "*.log"))
    list(map(os.unlink, surplus_logs(dict(zip(paths, map(os.path.getmtime, paths))), LOG_KEEP)))


def keep_log(eid: str, out: str) -> str | None:
    """The precheck's output kept durably (state root, keyed by the queue entry, the newest LOG_KEEP logs kept; the
    session scratchpad it once lived in is deleted with the session): its path, None when it could not be written."""
    logs = state_root("land-precheck")
    path = os.path.join(logs, f"{eid}.log")
    try:
        os.makedirs(logs, exist_ok=True)
        with open(path, "w") as f:
            f.write(out)
        _prune_logs(logs)
    except OSError as e:
        print_error(f"the precheck log of {eid} could not be kept ({e})")
        return None
    return path


def _kept(a: argparse.Namespace, out: str | None, clock: TimeSource, record: Callable[[str, str, float, str], Any] | None) -> str | None:
    """The precheck's output kept durably (keep_log), and its steps recorded as check statistics (`record`: entry, output,
    end, head -- checkcmd.precheck_recorder) when one is wired: the record outlives the log's prune."""
    if record is not None:
        record(a.entry, out or "", clock.time(), a.head)
    return keep_log(a.entry, out or "")


def _inbox_failure_noted(a: argparse.Namespace, store: ItemStore, why: str) -> None:
    """The failed inbox write on the change's item (`precheck.inbox_error`); never fatal. A compare-and-set over the
    client's own calls (the laptop's store is RemoteStore: merge_item is the server's alone), read again when the item
    moved meanwhile."""
    try:
        update_fresh(store, "change", a.entry, lambda item: {
            "precheck": {**((item.get("data") or {}).get("precheck") or {}), "inbox_error": why}})
    except StaleVersion:
        print_error(f"the inbox failure of {a.entry} could not be noted on its item (it kept moving)")
    except (Exception, SystemExit) as e:
        print_error(f"the inbox failure of {a.entry} could not be noted on its item ({e})")


def _refusal_told(a: argparse.Namespace, verdict: str, lines: list[str], store: ItemStore, clock: TimeSource, *, inbox: InboxSink) -> int:
    """Tell the change's author the precheck's verdict (inbox and stdout); exit code 1. A failing inbox write is retried,
    then said on stderr and on the change's item: the verdict is on stdout and recorded either way."""
    why = ""
    for attempt in range(INBOX_TRIES):
        try:
            inbox.write("land", verdict, [verdict], [l for l in lines if l.strip()][-40:], 1, cwd=a.repo)
            why = ""
            break
        except (Exception, SystemExit) as e:
            why = str(e)[:120] or type(e).__name__
            if attempt + 1 < INBOX_TRIES:
                clock.sleep(1)
    if why:
        print_error(f"the inbox write failed ({why}): the verdict of {a.entry} is here and on its item only")
        _inbox_failure_noted(a, store, why)
    print(verdict, flush=True)
    return 1


def _cancel_refused(a: argparse.Namespace, store: ItemStore, lines: list[str], last: str, log: str | None, *, clock: TimeSource, missing_row_said: set[str], runs: RunsReader, inbox: InboxSink) -> int:
    """The precheck refused change a.entry (`last`: its closing line): cancel it and tell its author. Exit code 1 when
    the verdict is NOT LANDED or the cancel failed, 0 when the change was decided already."""
    where = f" (log: {log})" if log else ""
    cancel = argparse.Namespace(wcmd="cancel", repo=a.repo, entry=a.entry, hold_for=None, hold_why=None,
                                why=f"the fast precheck refused it: {last}{where}")
    # NOT LANDED only when the cancel took: the landing check runs alongside and may have decided first (review
    # 2026-11-07: a change that LANDED was told NOT LANDED, "its queue entry is cancelled").
    try:
        rc = queue_command(cancel, store, clock=clock, missing_row_said=missing_row_said, runs=runs)
    except (Exception, SystemExit) as e:  # the store unreachable: the change is still queued, its check judges it
        print_error(f"could not cancel {a.entry}: {e}")
        verdict = (f"PRECHECK REFUSED {a.entry} ({a.head[:10]}): {last}; it could not be cancelled ({str(e)[:120]}), so "
                   f"the landing check still judges it -- `agentctl land cancel {a.entry}` to drop it, fix it in {a.repo}{where}")
        return _refusal_told(a, verdict, lines, store, clock, inbox=inbox)
    if rc != 0:
        print(f"the fast precheck refused {a.entry}, but it is already decided (no open change to cancel): its own "
              "verdict stands", flush=True)
        return 0
    verdict = (f"NOT LANDED: the fast precheck refused {a.entry} ({a.head[:10]}): {last}; its queue entry is cancelled{where}. "
               f"Fix it in {a.repo}, then land again")
    return _refusal_told(a, verdict, lines, store, clock, inbox=inbox)


def cmd_land_precheck(a: argparse.Namespace, store: ItemStore, *, clock: TimeSource, missing_row_said: set[str], runs: RunsReader, inbox: InboxSink,
                      record: Callable[[str, str, float, str], Any] | None = None, leases: LeaseSet) -> int:
    """The detached half of start_fast_precheck: run the repo's precheck, and on a refusal cancel the queued change."""
    # Its own process group, ended WHOLE at the bound (review 2026-11-07: subprocess.run killed only the script, so what
    # it started -- sbt, a test JVM -- lived on, and kept the output pipe, and so this wait, open): run_watched.
    t0 = clock.time()
    rc, out = run_watched([os.path.join(a.repo, FAST_PRECHECK), "--base", a.base, "--head", a.head], a.repo, None,
                          os.path.join(scratch(), f"agentctl-precheck-{a.entry}"), "precheck",
                          stall=FAST_PRECHECK_BOUND, wall=FAST_PRECHECK_BOUND, leases=leases)
    log = _kept(a, out, clock, record)
    note_precheck(a.entry, clock.time() - t0, rc, out, store, log=log)
    if rc is None:
        print(f"{out or ''}PRECHECK UNCHECKED: past its {FAST_PRECHECK_BOUND} s bound, ended with its children: "
              f"could not check, its landing check judges it (log: {log})", flush=True)
        return 0
    lines = (out or "").splitlines()
    print("\n".join(lines), flush=True)
    if rc != 1:
        return 0
    last = next((l for l in reversed(lines) if l.startswith("PRECHECK ")), lines[-1] if lines else "exit 1")
    why = precheck_reason(lines)
    last = f"{last} -- {why}" if why else last
    return _cancel_refused(a, store, lines, last, log, clock=clock, missing_row_said=missing_row_said, runs=runs, inbox=inbox)


def foreground_precheck(repo: str, main_ref: str, head: str, eid: str, a: argparse.Namespace, store: ItemStore, *, clock: TimeSource, missing_row_said: set[str], runs: RunsReader, inbox: InboxSink, leases: LeaseSet) -> int:
    """The fast precheck of queued change eid in THIS process (a land that waits for its verdict): 1 when it refused
    (its NOT LANDED or PRECHECK REFUSED line the last printed), else 0."""
    if not getattr(a, "no_fast_precheck", False) and os.access(os.path.join(repo, FAST_PRECHECK), os.X_OK):
        base = git(repo, "rev-parse", main_ref).strip()
        if cmd_land_precheck(argparse.Namespace(entry=eid, repo=repo, base=base, head=head), store, clock=clock, missing_row_said=missing_row_said, runs=runs, inbox=inbox, leases=leases) == 1:
            return 1
    return 0
