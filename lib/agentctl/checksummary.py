# agentctl, part `checksummary`: the check summary a change item carries: mirrored from the remote check's record and printed by `land status` (save_remote, remote_mirror, remote_check_lines)
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ports import ItemStore, QueueEntry
from agentctl.timefmt import parse_time
from agentctl.core import print_error
from agentctl.checkrows import check_run_record, with_run
from agentctl.agewords import fmt_age
from agentctl.waitingdir import ChangeRecords
from agentctl.checkrunjobs import REMOTE_WORKFLOW


def save_remote(d: str | None, e: QueueEntry, rem: dict[str, Any], st: ItemStore) -> None:
    """The remote check's record in the entry, saved at once (a replacement checker adopts it); `remote_run` mirrors the
    run for the push's hook and `land status`."""
    e["remote"] = rem
    if rem.get("run") is not None:
        e["remote_run"] = rem["run"]
    else:
        e.pop("remote_run", None)
    if d and e.get("seq") is not None:
        ChangeRecords(st, d).save(e)
    remote_mirror(e.get("id"), rem, st)


# WHAT A CHECKING CHANGE WAITS ON (2026-11-20: `land status <id>` said only "OPEN: checking for 25 min" for five changes
# whose checks ran, queued or were lost on ci-runner): the remote check's run, branch, jobs and progress go on the change
# item too, which every host's `land status` reads.
def remote_mirror(eid: Any, rem: dict[str, Any], st: Any) -> None:
    """rem's summary on change item eid (`check`), when it changed; quiet when the store cannot take it."""
    if not eid:
        return
    try:
        it = st.item("change", eid)
        new = mirror_update((it or {}).get("data") or {}, rem)
        if it and new:
            st.update_item("change", eid, it["version"], new)
    except Exception as e:  # the next poll mirrors it
        print_error(f"the check summary of {eid} was not mirrored ({str(e)[:160]}); the next poll will")


MIRRORED = ("branch", "run", "run_status", "status", "pushed_at", "progress_at", "unlisted_at", "jobs", "decided_at")


def mirror_update(d: dict[str, Any], rem: dict[str, Any]) -> dict[str, Any]:
    """What the change item's data `d` lacks of rem: its `check` summary, and -- once decided -- the run's rows in
    `check_runs`, linked to the change (checkrows.py)."""
    summary = {k: rem.get(k) for k in MIRRORED if rem.get(k) is not None}
    new: dict[str, Any] = {"check": summary} if d.get("check") != summary else {}
    if rem.get("status") and rem.get("run") is not None:
        runs = with_run(d.get("check_runs"), check_run_record(rem, rem.get("jobs") or ()))
        if runs != d.get("check_runs"):
            new["check_runs"] = runs
    return new


def remote_check_lines(c: dict[str, Any] | None, t: float) -> list[str]:
    """`land status <id>`'s lines for a checking change's remote check summary c (remote_mirror)."""
    if not c:
        return []
    return [remote_check_head(c, t)] + [remote_job_line(j, t) for j in c.get("jobs") or [] if j.get("conclusion") != "skipped"]


def remote_check_head(c: Any, t: Any) -> Any:
    return (f"check: {REMOTE_WORKFLOW} " + (f"run {c['run']}" if c.get("run") else "run not started yet")
            + f" on {c.get('branch')}, pushed {fmt_age(t - float(c.get('pushed_at') or t))} ago"
            + (f", {c['run_status']}" if c.get("run_status") else "")
            + (f", last progress {fmt_age(t - float(c['progress_at']))} ago" if c.get("progress_at") else "")
            + (f"; not in GitHub's run listing for {fmt_age(t - float(c['unlisted_at']))} (no runner can take it)"
               if c.get("unlisted_at") else ""))


def remote_job_line(j: Any, t: Any) -> Any:
    try:
        since = fmt_age(t - parse_time(j["started_at"]).timestamp()) if j.get("started_at") else None
    except (ValueError, TypeError):
        since = None
    if j.get("status") == "completed":
        what = j.get("conclusion")
    elif j.get("status") == "in_progress" and since:
        what = f"running {since}"
    else:
        what = "waiting for a runner slot" if j.get("status") == "queued" else j.get("status")
    return f"  {j.get('name')}: {what}"
