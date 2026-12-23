# agentctl, part `entryjoin`: a queued change joining the waiting entries when main is red: one change, one item
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statemachines import change_event
from agentctl.timefmt import iso_at
from agentctl.core import remote
from agentctl.waitingdir import wlog
from agentctl.queueslots import set_change
from agentctl.redfixes import fixes_of
from agentctl.waiting import note_waiting, waiting_commits
from agentctl.waitingcancel import supersede_older_waiting
from agentctl.ports import InboxSink, ItemStore, RunsReader


# ONE CHANGE, ONE ITEM (2026-11-18 07:15Z: `waiting: 6 — movies-sentry, movies-tg-inapp, flapmem, movies-sentry, ...`
# for the three changes of batch #36). A checked change meeting the red gate joined `waiting` through land's join: a
# waiting entry with an id of its own beside the queued one (status `joined`), and the server tick projected that entry
# into a second open change item -- every held change counted and listed twice by the status line, `land status`, the
# watchdog and the stats. Now the queued change ITSELF waits: its entry joins the waiting entries the batch reads (its
# tip the one it was checked at, its commits and counting fixes as land's join records them) and its item moves to
# `waiting`; the batch lands, rejects or supersedes it under the id its `land` printed. A `joined` entry still on disk
# (from before) is decided (waitingdir.entry_final): it was retired with its projection (docs/design/one-change-model.md).
QUEUE_ONLY_FIELDS = ("backlog_batch", "batch_alone", "push_alone", "remote_run")  # a check's, not a wait's


def queue_join(st: ItemStore, repo: str, d: str, e: dict[str, Any], tree: str, head: str, why: str | None = None, *,
               runs: RunsReader, inbox: InboxSink) -> int:
    """Under the landing lock, main red (or its checks failing only as its base fails, why): the checked change waits
    for green at `head` (ONE CHANGE, ONE ITEM, above); its WAITING note says why."""
    commits = waiting_commits(repo, f"{remote()}/main", head)
    supersede_older_waiting(st, d, e["worktree"], e.get("branch") or "", e["id"])
    for k in QUEUE_ONLY_FIELDS:
        e.pop(k, None)
    e.update(tip=head, commits=commits, fixes=sorted(fixes_of(repo, commits, st, runs=runs, inbox=inbox)))
    line = note_waiting(st, d, os.path.join(d, f"check-{e['id']}"), head, e["id"]) + (f": {why}" if why else "")
    # policy: red-gate
    set_change(st, d, e, "waiting", cause="gate-red", event=change_event(e, line, code=None, final=False), decided=iso_at(st.clock()))
    wlog(d, f"{e['id']}: {line}", st.clock())
    return 0
