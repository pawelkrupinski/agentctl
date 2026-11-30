# agentctl, part `ports`: the narrow views a command's call tree reads the world through: the time, CI runs, the inbox
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Protocol

Run = dict[str, Any]  # a workflow run as gh lists it (RUN_FIELDS)
Job = dict[str, Any]  # a run's job as `gh run view --json jobs` prints it


class TimeSource(Protocol):
    """What a reader of the time takes of the clock (clock.Clock, or a test's fake one): the wall's time, a monotonic
    time and a sleep."""

    def time(self) -> float: ...

    def monotonic(self) -> float: ...

    def sleep(self, secs: float) -> None: ...


class ListedRuns(Protocol):
    """One repository's runs on main as the readers listed them (ciruns.MainRuns): the gate's and the others', by
    workflow."""
    gate: dict[str, list[Run]]
    outside: dict[str, list[Run]]
    no_verdict: dict[str, Run | None]

    def runs_of(self, name: str) -> list[Run]: ...

    def lists(self) -> list[tuple[str, list[Run]]]: ...


class RunsReader(Protocol):
    """What a reader of CI runs takes of the one reader (ciruns.CiRuns): a workflow's runs on main, what was last
    listed, main's newest runs, a run's jobs and a repository's listed runs."""

    def main_runs(self, o_r: str, wfile: str, limit: int = 30, status: str | None = None,
                  fresh_for: float = 0) -> list[Run]: ...

    def last_listed(self, o_r: str, wfile: str, limit: int = 30, status: str | None = None) -> list[Run] | None: ...

    def recent_main(self, o_r: str, limit: int) -> list[Run]: ...

    def run_jobs(self, o_r: str, rid: Any) -> list[Job]: ...

    def kept_jobs(self, o_r: str, rid: Any) -> list[Job] | None: ...

    def main_runs_of(self, o_r: str) -> ListedRuns: ...


class InboxSink(Protocol):
    """What a writer of the inbox takes of it (inboxentry.InboxWriter, built by the composition root; a test's records
    what it was given): one entry written, or the entries a closed condition wrote acked. Every writer takes it as a
    parameter, `inbox` -- there is no process-wide one."""

    def write(self, command: str, verdict: Any, verdicts: Any, tail: Any, exit_code: Any, final: bool = True,
              cwd: str | None = None, reply: bool = False, item: Any = None) -> Any: ...

    def ack(self, ids: Any) -> None: ...
