# agentctl, part `dispatchcmd`: `agentctl dispatch`: a run started by hand, recorded with its owner, listed
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from argparse import Namespace
from collections.abc import Iterable
from typing import Any
from agentctl.ports import TimeSource
from agentctl.repos import default_repo, slug
from agentctl.paths import dispatches_dir
from agentctl.dispatchrecords import dispatch_records, record_dispatch
from agentctl.runowners import owner_gone, owner_text
from agentctl.dispatchrun import dispatch_run


DISPATCH_HELP = """Every CI run dispatched by hand has an owner record (~/.cache/agentctl/dispatches/): its failures are
routed to that owner (BRANCH RED in the inbox), and a run predicting main's next red is claimed and fixed like one.

  agentctl dispatch run <workflow> --ref <branch> [-f key=value ...] [--purpose "..."]
      `gh workflow run`, recorded: the worktree (the cwd's), CLAUDE_CODE_SESSION_ID / $AGENTCTL_AGENT_NAME,
      $CLAUDE_PID, the inputs, the run id once it shows.
  agentctl dispatch record --branch <branch> [--run <id>] [--workflow W] [-f key=value ...] [--purpose "..."]
      register a dispatch made another way (a script's own gh call).
  agentctl dispatch list
      every record: branch / run, owner, alive or gone, purpose.
Without a record, a measure/<user>/<sha>-<x> branch is matched to the worktree that holds <sha> (HEAD or reflog), a
check/<entry> branch to its queue entry's worktree."""


def parse_fields(fields: Iterable[str] | None) -> dict[str, str]:
    out = {}
    for kv in fields or []:
        k, sep, v = kv.partition("=")
        if not sep:
            raise SystemExit(f"agentctl: -f takes key=value (got {kv!r})")
        out[k] = v
    return out


def cmd_dispatch(a: Namespace, clock: TimeSource) -> int:
    o_r = slug(a.repo) if getattr(a, "repo", None) else default_repo()
    if a.dcmd == "list":
        return dispatch_list()
    inputs = parse_fields(a.field)
    if a.dcmd == "record":
        rec = record_dispatch(branch=a.branch, run_id=a.run, workflow=a.workflow, purpose=a.purpose, inputs=inputs or None,
                              now=clock.time())
        print(f"dispatch: recorded {rec.get('branch') or ''} run {rec.get('run_id') or '?'} → owner {owner_text(rec)}")
        return 0
    return dispatch_run(a, o_r, inputs, clock)


def dispatch_list() -> int:
    """`agentctl dispatch list`: every recorded dispatch, newest last, with whether its owner is still there."""
    recs = dispatch_records()
    if not recs:
        print(f"dispatch: no records ({dispatches_dir()})")
    for r in recs:
        unmatched = r.get("source") == "unmatched"
        print(f"{r.get('at', '?')} {r.get('branch') or ''} run {r.get('run_id') or '?'} {r.get('workflow') or ''}: "
              f"{'-' if unmatched else owner_text(r)} [{dispatch_owner_state(r, unmatched)}] {r.get('purpose') or ''}")
    return 0


def dispatch_owner_state(r: Any, unmatched: bool) -> str:
    """Where a recorded dispatch's owner stands: unmatched (no owner to find), gone, alive, or none recorded."""
    if unmatched:
        return "unmatched"
    gone = owner_gone(r)
    return "owner gone" if gone else "owner alive" if gone is False else "no owner"


