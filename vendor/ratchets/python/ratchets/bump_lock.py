"""ONE BUMP PER CONSUMER AT A TIME: an in-flight lock per consumer under the run folder's `locks/` (default
~/.cache/ratchets-bump/locks/<consumer>), taken before the worktree is made and released on every exit path.

The lock is a directory made by one `claim` (mkdir: atomic, one caller wins) holding a `holder` file of `key=value` lines: pid, host,
tag, start (epoch seconds), owner. A live holder refuses the bump (the message names it); a holder whose pid is dead on this host
is reported and taken over; a holder on another host, or a lock with no readable holder record, cannot be judged dead and refuses."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from ratchets.bump_ports import Host

HOLDER = "holder"


@dataclass(frozen=True)
class Holder:
    pid: int
    host: str
    tag: str
    start: int
    owner: str

    def render(self) -> str:
        return f"pid={self.pid}\nhost={self.host}\ntag={self.tag}\nstart={self.start}\nowner={self.owner}\n"

    def describe(self) -> str:
        return f"pid {self.pid} on {self.host}, bumping to {self.tag} since {self.start}, owner {self.owner or '-'}"


def parse_holder(text: Optional[str]) -> Optional[Holder]:
    """The holder a record names; None when there is no record or it is no holder."""
    cells = dict(line.split("=", 1) for line in (text or "").splitlines() if "=" in line)
    try:
        return Holder(int(cells["pid"]), cells["host"], cells["tag"], int(cells["start"]), cells.get("owner", ""))
    except (KeyError, ValueError):
        return None


def path_of(locks: str, consumer: str) -> str:
    return f"{locks}/{consumer}"


def take(host: Host, locks: str, consumer: str, tag: str, owner: str, now: int, say: Callable[[str], None]) -> Optional[str]:
    """None when the lock is now this process's; else why the bump must not go on (a live holder, or one that cannot be judged)."""
    path = path_of(locks, consumer)
    pid, hostname = host.identity()
    if not host.claim(path):
        held = parse_holder(host.read_text(f"{path}/{HOLDER}"))
        if held is None:
            return f"locked: {path} exists with no readable holder record (a bump that has not written it yet, or one that died)"
        if held.host != hostname or host.alive(held.pid):
            return f"locked: another bump of {consumer} is running ({held.describe()})"
        say(f"{consumer}: lock {path} was held by {held.describe()}, a dead process: taken over")
        host.remove_tree(path)
        if not host.claim(path):
            return f"locked: {path} was taken by another bump while taking it over"
    host.write_text(f"{path}/{HOLDER}", Holder(pid, hostname, tag, now, owner).render())
    return None


def release(host: Host, locks: str, consumer: str) -> None:
    host.remove_tree(path_of(locks, consumer))
