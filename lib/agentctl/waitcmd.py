# agentctl, part `waitcmd`: `wait run` and `wait file`: the waiters of a run's or a file's verdict, handed to the wait loop
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable
import re
from agentctl.tickknobs import knob_min_interval
from agentctl.core import print_error
from agentctl.repos import default_repo, slug
from agentctl.runverdict import file_verdict, foreign_loops_on, run_verdict
from agentctl.waitloop import Waiter, wait_all
from agentctl.ports import InboxSink
from agentctl.queuesubmit import UNTIL_DONE_WAIT

# A land queue entry's id, as land's QUEUED line prints it (20261220-195420-movies-month-review-fixes-954a8e).
LAND_QUEUE_ID = re.compile(r"^\d{8}-\d{6}-\S+$")


def run_ids_of(a: Any) -> tuple[Any, list[str]]:
    """(repo, run ids) of `wait run`: the legacy form `wait run <repo> <id>...` names the repo first. Exits on a non-numeric id."""
    ids, repo = list(a.ids), a.repo
    if any(LAND_QUEUE_ID.match(i) for i in ids):
        raise SystemExit("agentctl: wait run needs numeric run ids (action_run.id, the GITHUB_RUN_ID); a land queue id's "
                         f"verdict: {UNTIL_DONE_WAIT}")
    if ids and not ids[0].isdigit():  # legacy form: wait run <repo> <id>...
        repo = repo or ids[0]
        ids = ids[1:]
    if not ids or not all(i.isdigit() for i in ids):
        raise SystemExit("agentctl: wait run needs numeric run ids (action_run.id, the GITHUB_RUN_ID)")
    return repo, ids


def wait_run(a: Any, floor: float, cap: float, restarts: dict[str, Any], *, clock: Callable[[], float], inbox: InboxSink) -> Any:
    """`wait run`: one waiter per run id, each its own verdict, all waited on together."""
    repo, ids = run_ids_of(a)
    o_r = slug(repo) if repo else default_repo()
    waiters = []
    for i in dict.fromkeys(ids):
        others = foreign_loops_on(i)
        if others:
            print_error(f"note: other loops already poll run {i}: pids {others} (see `agentctl orphans`)")
        key = f"run-{o_r.replace('/', '_')}-{i}" + ("-landable" if a.until == "landable" else "")
        waiters.append(Waiter(key, (lambda i=i: run_verdict(o_r, int(i), a.until, a.tail)), clock))
    return wait_all(waiters, a.timeout, floor, cap, restarts, inbox=inbox)


def cmd_wait(a: Any, restarts: dict[str, Any], *, clock: Callable[[], float], inbox: InboxSink) -> Any:
    floor = knob_min_interval()
    cap = max(floor, min(300, a.interval))
    if a.kind == "run":
        return wait_run(a, floor, cap, restarts, clock=clock, inbox=inbox)
    path = os.path.abspath(a.target)
    key = "file-" + re.sub(r"[^\w.-]", "_", path)[-150:]
    return wait_all([Waiter(key, lambda: file_verdict(path, a.contains), clock)], a.timeout, min(floor, a.interval),
                    max(min(floor, a.interval), min(300, a.interval)), restarts, inbox=inbox)
