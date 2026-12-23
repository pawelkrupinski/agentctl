# agentctl, part `fixertold`: what the inbox is told of a fixer: its dispatch, its commits left unlanded, its recovery
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.core import attempt
from agentctl.procs import socket_host
from agentctl.paths import tilde
from agentctl.fixersession import fixer_label
from agentctl.fixerdispatchlog import dispatch_log
from agentctl.ports import InboxSink


def name_wrapper(store: Any, lease: Any, took: Any, p: Any, d: Any, wt: Any) -> Any:
    """Its wrapper, named in the lease from the start: one that dies before its first word is judged at once
    (red_reap_orphans), its stderr (fixer.log) the why -- never a silent 15-min lapse (the wrapper sends its own
    meta at its first poll)."""
    if store is not None and lease and took and "epoch" in took:
        attempt(lambda: store.set_meta(lease, took["epoch"], took["secret"],
                                       {"pid": p.pid, "host": socket_host(), "worktree": wt,
                                        "wrapper_log": os.path.join(d, "fixer.log")}),
                None, catch=(Exception,), what="red dispatch: the lease's meta was not written")


def announce(u: Any, num: Any, why: Any, cont: Any, rec: Any, p: Any, wt: Any, now: float, *, inbox: InboxSink) -> Any:
    """The dispatch line of reds/dispatch.log, told to the inbox; returns it."""
    how = " (resumed)" if rec["resume"] else " (continuing)" if cont else ""
    line = dispatch_log(u, f"DISPATCHED{how} pid {p.pid} in {wt} ({why}); log {rec['log']}", now)
    inbox.write("red", f"RED DISPATCHED: {u['workflow']} #{num} [{u.get('job')}] -> fixer session "
                       f"'{fixer_label({**rec, 'run': num})}' (`claude agents`) in {tilde(wt)} ({why})",
                [], [], 0, cwd=wt)
    return line


def told_unlanded(line: str, wt: Any, *, urgent: bool, inbox: InboxSink) -> None:
    """What a fixer's worktree under LAND AS YOU GO tells the owner's inbox: its commits escalated (urgent: the line is its
    own report) or landed at last (the recovery), under the fixer's worktree."""
    inbox.write("red fixer", line, [line] if urgent else [], [], 1 if urgent else 0, cwd=wt)
