# agentctl, part `landpushstep`: `agentctl land`'s push step
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
from agentctl.ports import LeaseSet, RunsReader
from agentctl.timefmt import iso_at
from agentctl.core import print_error, remote
from agentctl.gating import mark_gate_dirty
from agentctl.landpatterns import LAND_RETRIES
from agentctl.landrun import push_argv, push_bounds, run_watched, tool_env
from agentctl.landverdict import push_verdict
from agentctl.textfiles import append_text


def land_push(repo: str, main_ref: Any, log_path: Any, a: Any, clock: Any, store: Any, attempt: Any, head: str, *, missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader, leases: LeaseSet) -> Any:
    """One push of head to main, its output appended to the land log: land's exit code, or PUSH_AGAIN."""
    print_error(f"pushing {head[:10]} to {remote()}/main (attempt {attempt + 1}/{LAND_RETRIES + 1}; hook log: {log_path})")
    leases.note(f"push of {head[:10]}")
    a.pushed_at = clock.time()
    rc, out = run_watched(push_argv(remote(), head), repo, tool_env(), log_path, "push", **push_bounds(), leases=leases)
    if rc == 0:
        mark_gate_dirty()
    append_text(log_path, f"=== attempt {attempt + 1} {iso_at(clock.time())} {head}\n{out}\n")
    return push_verdict(repo, head, main_ref, log_path, a, clock, store, attempt, rc, out, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs)
