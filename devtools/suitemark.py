#!/usr/bin/env python3
"""devtools/suitemark.py verify|record <tree>: the record that the pre-push suite passed on a tree (hooks/pre-push, devtools/selfpush.py).

selfpush runs the slow suite BEFORE it takes the push lock, so the lock only covers fetch, rebase and push. For the
push to skip a suite that already passed, the hook needs proof it ran, not a flag anyone can set: the marker for tree T
is a file <dir>/<T> holding HMAC-SHA256(key, T), the key a random per-machine secret in <dir>/key (0600) made on first
use. Only a run of the hook's own `record` (after its suite, stress lane, e2e, gate and ratchets all passed) or selfpush's
`carry` writes one; an edited, copied or empty marker fails `verify` and the suite runs again.

`carry`: the suite passed on tree T over main M0; main then moved to M1 and the change was rebased to tree T'. When the
files the change touched (M0..T) and the files main moved (M0..M1) are DISJOINT, T' is T plus main's own passed
changes: the push carries T's marker to T'. Overlapping files, and so any possibility that the rebase merged two edits of one file, run the suite again."""
import hashlib
import hmac
import os
import secrets
import sys
from typing import Mapping, Optional


def marker_dir(environ: Mapping[str, str]) -> str:
    """Beside the push lock ($AGENTCTL_PUSH_LOCK or ~/.cache/agentctl/selfpush.lock), so a test's own lock gets its own markers."""
    lock = environ.get("AGENTCTL_PUSH_LOCK") or os.path.expanduser("~/.cache/agentctl/selfpush.lock")
    return os.path.join(os.path.dirname(lock), "suite-passed")


def _key(directory: str) -> bytes:
    path = os.path.join(directory, "key")
    os.makedirs(directory, exist_ok=True)
    tmp = f"{path}.{os.getpid()}"  # written whole, then linked into place: a reader never sees a half-written key
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(secrets.token_bytes(32))
    try:
        os.link(tmp, path)
    except FileExistsError:
        pass  # another first user won the race: its key is the one read below
    os.unlink(tmp)
    with open(path, "rb") as f:
        return f.read()


def _digest(directory: str, tree: str) -> str:
    return hmac.new(_key(directory), tree.encode(), hashlib.sha256).hexdigest()


def record(directory: str, tree: str) -> None:
    """The suite passed on `tree`: write its marker (atomically)."""
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, tree)
    tmp = f"{path}.{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(_digest(directory, tree))
    os.replace(tmp, path)


def verify(directory: str, tree: str) -> bool:
    try:
        with open(os.path.join(directory, tree)) as f:
            return hmac.compare_digest(f.read().strip(), _digest(directory, tree))
    except OSError:
        return False


def carry(directory: str, tested: Optional[str], new: str, own: set[str], moved: set[str]) -> bool:
    """Mark `new` passed because `tested` is (verified) passed and the change's files `own` and main's `moved` files do not meet."""
    if tested is None or own & moved or not verify(directory, tested):
        return False
    record(directory, new)
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("verify", "record"):
        print(__doc__.split("\n")[0], file=sys.stderr)
        return 2
    directory = marker_dir(os.environ)
    if argv[1] == "record":
        record(directory, argv[2])
        return 0
    return 0 if verify(directory, argv[2]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
