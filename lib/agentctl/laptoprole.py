# agentctl, part `laptoprole`: THE LAPTOP ROLE: which machine holds the laptop duties (a lease), this machine's id, and the standby line of the others
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import sys
from typing import Any, Callable, TypeGuard
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import day_hhmmz
from agentctl.govknobs import knob_laptop_role_ttl
from agentctl.core import print_error
from agentctl.paths import state_root
from agentctl.leases import lease_meta
from agentctl.laptoproleholder import (
    LAPTOP_ROLE_LEASE, laptop_role_holder, laptop_role_line, laptop_role_standby, machine_id, role_host)
from agentctl.ports import InboxSink, LeaseRows


LAPTOP_ROLE_MAX = 100 * 365 * 86400


def laptop_role_path():
    return state_root("laptop-role.json")


def _laptop_role_ttl():
    return knob_laptop_role_ttl()


def _renewed_role(store: LeaseRows, mine: dict[str, Any], t: float) -> bool:
    """This machine's lease renewed by its state file's epoch and secret (ok, or no progress to record)."""
    return store.renew(LAPTOP_ROLE_LEASE, mine["epoch"], mine["secret"], f"beat {t}", _laptop_role_ttl()) in ("ok", "no_progress")


def _acquired_role(store: LeaseRows, me: str, t: float, row: dict[str, Any] | None):
    """The role acquired by this machine (True, its row), else (False, the holder's row)."""
    got = store.acquire(LAPTOP_ROLE_LEASE, me, _laptop_role_ttl(), LAPTOP_ROLE_MAX, progress=f"beat {t}",
                        meta={"kind": "laptop-role", "host": role_host(), "machine_id": machine_id(),
                              "since": t, "took_from": (row or {}).get("holder")})
    if "held" in got:
        return False, store.get(LAPTOP_ROLE_LEASE)
    write_json(laptop_role_path(), {"epoch": got["epoch"], "secret": got["secret"], "holder": me, "since": t})
    return True, store.get(LAPTOP_ROLE_LEASE)


def _role_row_live(row: dict[str, Any] | None, t: float) -> TypeGuard[dict[str, Any]]:
    """Whether the role's lease row has a holder and has not expired."""
    return bool(row and row.get("holder") and float(row.get("expires_at") or 0) > t)


def laptop_role(store: LeaseRows, t: float | None = None, take: bool = False):
    """This machine's claim on the laptop role: (True, its lease row) when it holds it (acquired, or renewed by this
    pass), else (False, the other holder's live row). take: the role taken over from a live holder (`laptop take`)."""
    t = store.clock() if t is None else t
    me = laptop_role_holder()
    row = store.get(LAPTOP_ROLE_LEASE)
    if not _role_row_live(row, t):  # free or expired
        return _acquired_role(store, me, t, row)
    mine = read_record(laptop_role_path()) or {}
    if row["holder"] != me and not take:
        return False, row
    if row["holder"] == me and mine.get("epoch") == row.get("epoch") and _renewed_role(store, mine, t):
        return True, store.get(LAPTOP_ROLE_LEASE)
    # taken over (`laptop take`), or ours from a state file this machine lost: the lease is begun again
    store.revoke(LAPTOP_ROLE_LEASE, f"taken by {me}" if row["holder"] != me else "renewed after a restart")
    return _acquired_role(store, me, t, row)


def laptop_role_step(store: LeaseRows, *, inbox: InboxSink) -> bool:
    """The sync loop's first step: the role claimed or renewed. Standby: said to this machine's owner ONCE per holder
    (its inbox), then only in `agentctl status`. Returns True when this machine holds the role."""
    st = store
    held, row = laptop_role(st)
    rec = read_record(laptop_role_path()) or {}
    if held:
        if rec.get("told"):
            rec.pop("told", None)
            write_json(laptop_role_path(), rec)
        return True
    if rec.get("told") != (row or {}).get("holder"):
        line = f"LAPTOP STANDBY: {laptop_role_line(row or {})}"
        inbox.write("laptop", line, [line], [], 1)
        print_error(line)
        write_json(laptop_role_path(), {**rec, "told": (row or {}).get("holder")})
    return False


def _laptop_status(st: Any) -> Any:
    row = st.get(LAPTOP_ROLE_LEASE)
    since = day_hhmmz(lease_meta(row).get("since") or 0)
    print(status_text(laptop_role_standby(st), row, f"{role_host()}, {machine_id()}", since))
    return 0


def status_text(standby: str | None, row: dict[str, Any] | None, this_machine: str, since: str) -> str:
    """`laptop status`: the standby line when another machine holds the role, else whether this machine holds it (`since`: when
    it took it) or the role is free."""
    if standby:
        return standby
    if row and row.get("holder"):
        return f"laptop role held by this machine ({this_machine}) since {since}"
    return "laptop role: free (the next sync pass takes it)"


def _laptop_take_declined(line: Any, yes: Any) -> Any:
    """A standby laptop's `take` goes on only confirmed (--yes, or `yes` typed); the reason printed when it does not."""
    if not line or yes:
        return False
    if not sys.stdin.isatty():
        print(f"{line}\nNOT TAKEN: confirm with `agentctl laptop take --yes`")
        return True
    if input(f"{line}\nTake the laptop role for {role_host()}? Type yes: ").strip() != "yes":
        print("NOT TAKEN")
        return True
    return False


def cmd_laptop(a: argparse.Namespace, st: LeaseRows):
    """`agentctl laptop status|take [--yes]`: who holds the laptop role; take it for this machine."""
    if a.lcmd == "status":
        return _laptop_status(st)
    line = laptop_role_standby(st)
    if _laptop_take_declined(line, a.yes):
        return 1
    held, row = laptop_role(st, take=bool(line))
    text, code = take_outcome(held, row, f"{role_host()} ({machine_id()})")
    print(text)
    return code


def take_outcome(held: bool, row: dict[str, Any] | None, this_machine: str) -> tuple[str, int]:
    """`laptop take`'s line and exit code: taken when this machine holds the role now, else who does."""
    if held:
        return f"TAKEN: laptop role held by {this_machine}", 0
    return f"NOT TAKEN: {laptop_role_line(row or {})}", 1


LAPTOP_HOLDER_CALLS = ("acquire", "take", "revoke")


def laptop_role_speaks(store: LeaseRows, role: str | None):
    """None when a client naming `role` (X-Agentctl-Role; None: names none) speaks for the laptop; else why not."""
    row = store.get(LAPTOP_ROLE_LEASE)
    if not row:  # no role ever held (a fresh store, one machine, tests): nothing to refuse
        return None
    held_by = f"{laptop_role_line(row).split(';')[0]}, and this client is"
    return role_refusal(row, role, store.clock(), held_by)


def role_refusal(row: dict[str, Any], role: str | None, now: float, held_by: str) -> str | None:
    """Why a client naming `role` does not speak for the laptop whose role lease is `row` at time `now`, led by `held_by`
    (who holds the role); None when it does (it holds the role, or the lease is free or lapsed)."""
    if role is None:
        return f"{held_by} an agentctl from before the laptop role"
    if not row.get("holder") or float(row.get("expires_at") or 0) <= now or row["holder"] == role:
        return None
    return f"{held_by} {role}"


def _call_holder(store: LeaseRows, method: str, body: dict[str, Any]):
    """The holder a store call names (a revoke's is the lease's own), or None."""
    args, kw = body.get("args") or [], body.get("kwargs") or {}
    if method != "revoke":
        return _named_arg(args, kw, "holder", 1)
    name = _named_arg(args, kw, "name", 0)
    return (store.get(name) or {}).get("holder") if isinstance(name, str) else None


def _named_arg(args: list[Any], kw: dict[str, Any], key: str, position: int):
    """A store call's argument, by keyword else by position (None when absent)."""
    if key in kw:
        return kw[key]
    return args[position] if len(args) > position else None


def laptop_role_refusal(store: LeaseRows, path: str, body: object, role: str | None):
    """THE STORE ENFORCES THE ROLE: a `laptop:` lease (a fixer, an owner, a claim) is acquired, taken or revoked only by
    the machine that holds the laptop role (laptop_role_speaks; pawel-mbp's agentctl on 2026-11-18/19 named none). The
    refusal's text, or None."""
    m = path[len("/v1/store/"):] if path.startswith("/v1/store/") else ""
    if m not in LAPTOP_HOLDER_CALLS or not isinstance(body, dict):
        return None
    holder = _call_holder(store, m, body)
    if not str(holder or "").startswith("laptop:"):
        return None
    why = laptop_role_speaks(store, role)
    return f"STANDBY: {holder} refused: {why}" if why else None


class SyncRole:
    """ONE MACHINE HOLDS THE LAPTOP ROLE: a standby machine runs none of the laptop's duties (`duty`). `held` is None
    until the loop has claimed it (a step run on its own: a test)."""

    def __init__(self, store: Any, *, inbox: InboxSink):
        self.inbox = inbox
        self.store = store
        self.held = True  # until a claim says this machine stands by

    def claim(self) -> None:
        self.held = laptop_role_step(self.store, inbox=self.inbox)

    def duty(self, fn: Callable[[], Any]) -> Callable[[], Any]:
        return lambda: fn() if self.held else None
