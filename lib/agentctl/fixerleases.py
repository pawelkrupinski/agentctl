# agentctl, part `fixerleases`: the leases a dispatched fixer's wrapper holds: taken, named in their meta, released with the verdict
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.timefmt import iso_at
from agentctl.fixerknobs import knob_bg_poll
from agentctl.procs import process_start, socket_host
from agentctl.store import StoreAuthFailed, StoreUnavailable
from agentctl.redrecord import red_lease
from agentctl.red import RED_FIXER_MAX, RED_FIXER_TTL, RED_RELEASE_ASKS
from agentctl.heldlease import HeldLease
from agentctl.reddecision import verdict_cut
import json
import os
from typing import Any, Callable, Iterable, Protocol


class FixerLeases:
    """The leases of one fixer run (ONE FIXER LIFECYCLE: HeldLease keeps each as an owner's are): taken from the dispatcher's
    secrets, their meta (who runs the session) sent at the polls until the store answers, released with the verdict."""

    def __init__(self, st: Any, record: Any, environ: Any, sleep: Any, clock: Callable[[], float]) -> None:
        self.st, self.record, self.poll, self.clock = st, record, knob_bg_poll(), clock
        self.environ, self.sleep = environ, sleep  # the process's environment and its wall sleep, from the composer
        self.rec = record.rec
        self.num, self.wt = self.rec["run"], self.rec["worktree"]
        self.held: list[Any] = []
        self.own: Any = None
        self.meta: dict[str, Any] = {}
        self.meta_due = False

    def triples(self) -> Any:
        return [h.triple() for h in self.held]

    def take(self) -> bool:
        """Its leases (an orphan's fixer, with no offer, takes one of its own). False: another fixer is on the red."""
        rec = self.rec
        name, epoch = rec.get("lease"), rec.get("epoch")
        secret = self.environ.pop("AGENTCTL_LEASE_SECRET", None)
        secrets = json.loads(self.environ.pop("AGENTCTL_LEASE_SECRETS", None) or "{}")
        extra = [(x["name"], x["epoch"], secrets.get(x["name"])) for x in rec.get("extra_leases") or []]
        if not name:
            name = red_lease(f"orphan-{os.path.basename(self.wt)}")
            took = self.st.acquire(name, f"laptop:fixer:red-fixer-{self.num}", RED_FIXER_TTL, RED_FIXER_MAX,
                                   progress="start", meta={"kind": "fixer", "worktree": self.wt, "gate": False})
            if "held" in took:
                rec.update(pid=os.getpid(), ended=iso_at(self.st.clock()), rc=0, verdict=f"DUPLICATE: {took['held']['holder']} is on it")
                self.record.save()
                print(f"RED FIXER {rec['workflow']} #{self.num}: DUPLICATE")
                return False
            epoch, secret = took["epoch"], took["secret"]
        # ONE FIXER LIFECYCLE: its leases kept as an owner's are (HeldLease: a lapse taken again, a red that ended is no
        # failure); the holder is the dispatcher's, read from the lease's own epoch
        self.own = HeldLease(name, epoch, secret, rec.get("holder"), RED_FIXER_TTL)
        self.held = [self.own] + [HeldLease(n_, e_, s_, rec.get("holder"), RED_FIXER_TTL) for n_, e_, s_ in extra]
        return True

    def register(self) -> None:
        """Its record and lease meta say who runs it (the meta is sent at the polls when the store did not answer)."""
        rec, own = self.rec, self.own
        session, me = rec.get("session"), os.getpid()  # session: known once `claude agents` lists it (--bg picks its id)
        self.meta = {"worktree": self.wt, "session": session, "pid": me, "process_start": process_start(me), "log": rec["log"], "host": socket_host(),
                     "wrapper_log": os.path.join(os.path.dirname(os.path.abspath(self.record.path)), "fixer.log")}
        try:
            row = self.st.get(own.name)
            if row and row["epoch"] == own.epoch and row["secret"] == own.secret:
                own.holder = own.holder or row.get("holder") or None
                for h in self.held:
                    h.holder = h.holder or own.holder
                rec["holder"] = own.holder
                self.st.note(*own.triple(), f"dispatched: {rec.get('why')}")
                self.meta_due = not fixer_meta_sent(self.st, self.triples(), self.meta, self.clock())
        except StoreUnavailable as e:  # its lease unread: the meta is sent at the polls below
            print(f"{iso_at(self.st.clock())} the store did not answer ({e}): the leases' meta is sent again", flush=True)
            self.meta_due = True
        rec.update(pid=me, process_start=process_start(me), session=session, lease=own.name, epoch=own.epoch)
        self.record.save()

    def note(self, text: str) -> None:
        """Say `text` on the red's lease: a store that does not answer is skipped (the lease lapses by its TTL)."""
        try:
            self.st.note(*self.own.triple(), text)
        except StoreUnavailable:
            pass

    def send_meta_due(self) -> None:
        if self.meta_due:
            self.meta_due = not fixer_meta_sent(self.st, self.triples(), self.meta, self.clock())

    def flush_meta(self) -> None:
        """Never sent while the session ran: before the release, so a resume finds its session."""
        if self.meta_due:
            fixer_meta_sent(self.st, self.triples(), self.meta, self.clock())

    def adopt_session(self, session: str, transcript: Any, bid: Any) -> None:
        """The lease's meta first, the record after: a record that names the session means the lease carries it too
        (2026-11-25 run 45702726773: a reader of the record found the lease's session None)."""
        self.meta.update(session=session, log=transcript or self.rec["log"], bg_id=bid)
        self.meta_due = not fixer_meta_sent(self.st, self.triples(), self.meta, self.clock())

    def release_cancelled(self) -> None:
        """The wrapper is stopped: every lease released at once, or left to lapse by its TTL."""
        for n_, e_, s_ in self.triples():
            try:
                self.st.release(n_, e_, s_, outcome="STOPPED: the fixer's wrapper was stopped")
            except StoreUnavailable:  # it lapses by its TTL instead
                pass

    def release_all(self, verdict: Any, tail: Any) -> None:
        for lease in self.triples():
            self._release(lease, verdict, tail)

    def _release(self, lease: Any, verdict: Any, tail: Any) -> None:
        """Release one lease with the verdict: a store that does not answer is asked again, a poll apart."""
        n_, e_, s_ = lease
        for left in range(RED_RELEASE_ASKS, 0, -1):
            now = self.st.clock()  # per ask: the asks are a poll apart, each line says when ITS ask failed
            try:
                self.st.release(n_, e_, s_, outcome=verdict_cut(verdict), notes="\n".join(tail[-8:]))
                return
            except StoreAuthFailed as e:  # refused, not unanswered: the laptop's tick revokes it (red_reap_orphans)
                print(f"{iso_at(now)} could not release {n_} ({e}): the tick revokes it", flush=True)
                return
            except StoreUnavailable as e:  # never answered: the lease lapses by its TTL, and the red is offered again
                print(f"{iso_at(now)} could not release {n_} ({e}){'' if left > 1 else ': it lapses by its TTL'}", flush=True)
                self.sleep(self.poll)  # wall: waits on and times real processes and threads


class MetaStore(Protocol):
    """What sending a fixer's meta asks of the store (store.Store / RemoteStore, a test's fake): one lease's meta merged."""

    def set_meta(self, name: str, epoch: int, secret: str, meta: dict[str, Any]) -> None: ...


def fixer_meta_sent(st: MetaStore, leases: Iterable[tuple[str, int, str]], meta: dict[str, Any], now: float) -> bool:
    """Merge a fixer's meta (worktree, session, pid, log: a resume finds its session by it) into its leases, the store
    keeping only its holder's: True, or False when the store did not answer and the wrapper must send it again."""
    try:
        for n_, e_, s_ in leases:
            st.set_meta(n_, e_, s_, meta)
        return True
    except StoreUnavailable as e:
        print(f"{iso_at(now)} the store did not answer ({e}): the leases' meta is sent again", flush=True)
        return False
