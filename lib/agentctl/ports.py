# agentctl, part `ports`: the narrow views a command's call tree reads the world through: the time, CI runs, the inbox
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import enum
from contextlib import AbstractContextManager
import subprocess
from typing import Any, Callable, Collection, Protocol, Sequence
from agentctl.machine import GovernedMachine as GovernedMachine  # re-exported: the machine port, read here with the others (defined beside MachineProbe: pressure comes before ports)

Run = dict[str, Any]  # a workflow run as gh lists it (RUN_FIELDS)
Job = dict[str, Any]  # a run's job as `gh run view --json jobs` prints it
Snapshot = dict[str, Any]  # the CI snapshot (ci_snapshot): branches, runs, gate rows ...: JSON-shaped
BranchEntry = dict[str, Any]  # one branch run's row of the snapshot's `branches`: run, workflow, branch, owner, red, alive, orphan, ...
QueueEntry = dict[str, Any]  # a land queue entry (ChangeRecords): id, seq, worktree, branch, head, commits, status, ...
Item = dict[str, Any]  # a store item row: type, id, state, version, entered_at, deadline, level, data (a dict)
FlowDecision = tuple[Run, bool] | tuple[None, None]  # a watched flow's run and whether it is green; (None, None): a convergence that never started
RedUnit = dict[str, Any]  # one failing job of a red run (red_units): workflow, job, kind, line, run, runs, names, gate
Observation = dict[str, Any]  # a red's observation (red_obs_of_units): key, workflow, red_kind, jobs, job, run, runs_list, ...


class TimeSource(Protocol):
    """What a reader of the time takes of the clock (clock.Clock, or a test's fake one): the wall's time, a monotonic
    time and a sleep."""

    def time(self) -> float: ...

    def monotonic(self) -> float: ...

    def sleep(self, secs: float) -> None: ...


class LandShell(Protocol):
    """The land's command runner over its worktree (landworktree's `sh`): one command's arguments, its finished process."""

    def __call__(self, *args: str) -> "subprocess.CompletedProcess[str]": ...


class ListedRuns(Protocol):
    """One repository's runs on main as the readers listed them (ciruns.MainRuns): the gate's and the others', by
    workflow."""
    gate: dict[str, list[Run]]
    outside: dict[str, list[Run]]
    no_verdict: dict[str, Run | None]

    def runs_of(self, name: str) -> list[Run]: ...

    def lists(self) -> list[tuple[str, list[Run]]]: ...


class ItemStore(Protocol):
    """What the readers and writers of a machine's items take of the store (store.Store, RemoteStore, CurrentStore; a test's
    fake): an item by type and id, a type's items, one created, moved by compare-and-set, or its data merged, the next
    number of a counter, and the store's clock."""

    clock: Callable[[], float]

    def item(self, typ: str, iid: str) -> Item | None: ...

    def items(self, typ: str, states: Collection[str] | None = None) -> list[Item]: ...

    def items_where(self, typ: str, states: Collection[str] | None = None, since: float | None = None,
                    worktree: str | None = None, head: str | None = None, id_part: str | None = None,
                    data_keys: Collection[str] | None = None) -> list[Item]: ...

    def put_item(self, typ: str, iid: str, state: str, data: dict[str, Any] | None = None) -> Item | None: ...

    def transition(self, typ: str, iid: str, to: str, expect_version: int, data: dict[str, Any] | None = None,
                   event: dict[str, Any] | None = None, deadline_s: float | None = None, level: int | None = None) -> int: ...

    def update_item(self, typ: str, iid: str, expect_version: int, data: dict[str, Any]) -> int: ...

    def merge_item(self, typ: str, iid: str, data: dict[str, Any]) -> Item | None: ...

    def next_seq(self, key: str) -> int: ...


class MetaRows(Protocol):
    """What a reader and writer of the store's meta rows take of it (store.Store, RemoteStore, CurrentStore; a test's fake)."""

    def meta_get(self, k: str, default: str | None = None) -> str | None: ...

    def meta_set(self, k: str, v: object) -> None: ...


class StoreOffers(Protocol):
    """What a closer of a store's offers takes of it: one offer closed with its outcome."""

    def close_offer(self, item: str, why: str) -> None: ...

    def offer_of(self, item: str) -> dict[str, Any] | None: ...


class MetaItemStore(ItemStore, MetaRows, Protocol):
    """A store whose items and meta rows a step reads and writes (a cursor kept beside the items it scans for)."""


class LeaseRows(Protocol):
    """What a holder of a lease takes of the store (leasetable.LeaseTable through Store, RemoteStore, CurrentStore; a test's
    fake): a lease by name, acquired or taken back, its holder's beat, and the holder's meta merged."""

    clock: Callable[[], float]

    def get(self, name: str) -> dict[str, Any] | None: ...

    def acquire(self, name: str, holder: str, ttl: float, max_hold: float, progress: str = "", item: str | None = None,
                meta: dict[str, Any] | None = None) -> dict[str, Any]: ...

    def renew(self, name: str, epoch: int, secret: str, progress: str, ttl: float, note: str | None = None) -> str: ...

    def revoke(self, name: str, outcome: str) -> bool: ...

    def release(self, name: str, epoch: int, secret: str, outcome: str | None = None, notes: object = None) -> str: ...

    def set_meta(self, name: str, epoch: int, secret: str, meta: dict[str, Any]) -> None: ...


class LeaseHolding(Protocol):
    """One lease a process holds, as the set of them reads it (leases.LeaseHold): its name and live row, renewed with the
    holder's progress, noted with what the holder does."""

    name: str
    lease: dict[str, Any] | None

    def renew(self, progress: object) -> str: ...

    def note(self, step: str) -> None: ...


class LeaseSet(Protocol):
    """THE LEASES A PROCESS HOLDS (leases.HeldLeases, the one its Context carries): a hold joins it on acquire and leaves
    on release; the work's progress renews them all (beat), and what the holder does is noted in the landing lease."""

    landing: LeaseHolding | None

    def join(self, hold: LeaseHolding) -> None: ...

    def leave(self, hold: LeaseHolding) -> None: ...

    def beat(self, progress: object = None) -> None: ...

    def note(self, step: str) -> None: ...


class QueueStore(ItemStore, LeaseRows, Protocol):
    """The store the land queue reads and writes: its changes' items, and the leases its check trees and checkers hold."""


class WatchFollowing(Protocol):
    """What a follower's loop takes of its claim on a landed sha's watch (watchclaim.WatchClaim): renewed at every poll, given
    up, or finished with the verdict it printed."""

    def renew(self) -> None: ...

    def release(self) -> None: ...

    def finish(self, state: str, line: str, red_runs: Sequence[tuple[str, int | None]] = ()) -> None: ...


class StoreEvents(Protocol):
    """What a reader of the store's event feed takes of it: the feed after a cursor, and one item's events in order."""

    def events(self, after: int = 0, limit: int = 500) -> list[dict[str, Any]]: ...

    def item_events(self, typ: str, iid: str) -> list[dict[str, Any]]: ...


class StatsStore(ItemStore, MetaRows, StoreEvents, Protocol):
    """The store a stats pass reads (items and events) and marks its sent records in (meta rows)."""


class MetaOffers(MetaRows, StoreOffers, Protocol):
    """A store whose meta rows and offers a red's bookkeeping reads, writes and closes."""


class LeaseListing(Protocol):
    """What a reader of the leases under a prefix takes of the store (Store, RemoteStore, CurrentStore; a test's fake)."""

    clock: Callable[[], float]

    def list(self, prefix: str) -> list[dict[str, Any]]: ...


class RoutingStore(ItemStore, LeaseRows, Protocol):
    """What routing an alert reads of the store: its items, and a lease row by name (a red's, an owner's)."""


class RedStore(MetaOffers, LeaseListing, RoutingStore, Protocol):
    """The store a red's tick, its observations and its holders read and write: items, meta rows, offers and the leases
    under a prefix and by name."""


class RunsReader(Protocol):
    """What a reader of CI runs takes of the one reader (ciruns.CiRuns): a workflow's runs on main, what was last
    listed, main's newest runs, a filtered listing, a run's jobs and a repository's listed runs."""

    def main_runs(self, o_r: str, wfile: str, limit: int = 30, status: str | None = None,
                  fresh_for: float = 0) -> list[Run]: ...

    def last_listed(self, o_r: str, wfile: str, limit: int = 30, status: str | None = None) -> list[Run] | None: ...

    def recent_main(self, o_r: str, limit: int) -> list[Run]: ...

    def listed(self, o_r: str, *filters: str, limit: int, fields: str = ...) -> list[Run]: ...

    def run_jobs(self, o_r: str, rid: Any) -> list[Job]: ...

    def kept_jobs(self, o_r: str, rid: Any) -> list[Job] | None: ...

    def main_runs_of(self, o_r: str) -> ListedRuns: ...


class SlotTicket(Protocol):
    """What a check slot takes of the governor's ticket it holds (govticket.GovTicket): how long its admission waited, its
    record (the cores charged), and its release."""
    @property
    def waited(self) -> float: ...

    @property
    def rec(self) -> dict[str, Any]: ...

    def release(self) -> None: ...


class MeteredMachine(Protocol):
    """What the usage record of a governed job takes of the machine (machine.MachineProbe): its cores and its one-minute load."""

    def cores(self) -> int: ...

    def load1(self) -> float: ...


class CheckRegistry(Protocol):
    """What a reader of stored probes takes of the registry (conditionregistry.ConditionRegistry, built by cli): the check of a
    probe's kind, which runs on the probe's args and answers (verdict, text)."""

    def check(self, kind: str) -> Callable[[dict[str, Any]], tuple[Any, str]]: ...


class AgentGovernor(Protocol):
    """What the escalation dispatcher asks of the governor before it launches a governed agent session (agentgovernor.py's
    GovernorAdmission, built by the composition root; a test's refuses on demand): why the laptop does not admit one now
    (starved or full), None when it does. Asked, never waited on: the dispatcher's offer waits for the next tick."""

    def hold(self, label: str) -> str | None: ...


class InboxSink(Protocol):
    """What a writer of the inbox takes of it (inboxentry.InboxWriter, built by the composition root; a test's records
    what it was given): one entry written, or the entries a closed condition wrote acked. Every writer takes it as a
    parameter, `inbox` -- there is no process-wide one."""

    def write(self, command: str, verdict: Any, verdicts: Any, tail: Any, exit_code: Any, final: bool = True,
              cwd: str | None = None, reply: bool = False, item: Any = None) -> Any: ...

    def ack(self, ids: Any) -> None: ...

    def opening(self) -> AbstractContextManager[None]: ...


class SleepSource(Protocol):
    """The host's recent sleeps (hostsleep.SleepLog, the process's one, on its Context; a test's fixed list)."""

    def intervals(self) -> list[tuple[float, float]]: ...


class CheckoutRepo(Protocol):
    """A working checkout as binfollow asks of it (gitrepo.SubprocessGitRepo / InMemoryGitRepo): the commit graph (the subset
    of GitRepo it reads), the branch it is on, whether it is safe to move, the remote's main, and the one move it ever
    makes -- a fast-forward (never a merge, rebase or reset)."""

    def resolve(self, rev: str) -> str | None: ...

    def is_ancestor(self, a: str, b: str) -> bool: ...

    def current_branch(self) -> str | None:
        """The branch HEAD is on, None for a detached HEAD."""
        ...

    def dirty(self) -> bool:
        """Whether a tracked file is modified or staged (a merge, cherry-pick or revert going on shows so; a rebase detaches HEAD)."""
        ...

    def fetch(self) -> bool:
        """The remote's main fetched as origin/main; False when it could not be."""
        ...

    def fast_forward(self, to: str) -> bool:
        """The checked-out branch moved to `to` when `to` contains HEAD; False (and nothing changed) otherwise."""
        ...


class CloneHold(enum.Enum):
    """Whether a caller already holds the clone shared (clones.clone_shared yields HELD): a frame under a hold passes it down,
    so a nested use goes on without taking the lock again -- whose gate a waiting swap holds, so taking it again would
    wait on the caller's own hold."""
    NOT_HELD = "not held"  # an entry point: take the clone shared
    HELD = "held"  # the caller holds it shared already
