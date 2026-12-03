# agentctl, part `checklog`: THE CHECK LOG -- the port the check records are kept behind, its file (append-only JSON lines under the state root) and its in-memory twin
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import glob
import json
import os
import re
from typing import Any, Iterable, Optional, Protocol
from agentctl.checkrecord import CheckRec
from agentctl.filelock import FileLock
from agentctl.paths import state_root
from agentctl.statefile import note_failure, read_record, write_json


class CheckLog(Protocol):
    """Where check records are kept: append is idempotent by each record's `key` and returns how many were new."""

    def append(self, records: Iterable[CheckRec]) -> int: ...

    def read(self, since: float = 0.0) -> list[CheckRec]: ...

    def keys(self) -> set[str]: ...


class InMemoryCheckLog:
    """The same contract in memory (tests, and a dry run): records by key, in the order first appended."""

    def __init__(self) -> None:
        self._rows: dict[str, CheckRec] = {}

    def append(self, records: Iterable[CheckRec]) -> int:
        new = [r for r in records if r["key"] not in self._rows]
        self._rows.update({r["key"]: r for r in new})
        return len({r["key"] for r in new})

    def read(self, since: float = 0.0) -> list[CheckRec]:
        return [r for r in self._rows.values() if float(r.get("end") or r.get("start") or 0) >= since]

    def keys(self) -> set[str]:
        return set(self._rows)


def check_log_path() -> str:
    return state_root("checkstats", "checks.jsonl")


class FileCheckLog:
    """The log as <state root>/checkstats/checks.jsonl, appended under an flock (a write costs no network and a
    concurrent writer's lines never interleave); a line that is no JSON (a torn write) is skipped when read."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or check_log_path()

    def _rows(self) -> list[CheckRec]:
        if not os.path.exists(self.path):
            return []
        out: list[CheckRec] = []
        with open(self.path) as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError as e:  # a torn write: told, the rest of the log still read
                    note_failure("a line of the check log is no JSON", e)
        return out

    def append(self, records: Iterable[CheckRec]) -> int:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with FileLock(self.path + ".lock"):  # a lock of the append alone; nothing is read or computed under it but the keys
            have = {r["key"] for r in self._rows()}
            new: dict[str, Any] = {r["key"]: r for r in records if r["key"] not in have}
            if new:
                with open(self.path, "a") as f:
                    f.write("".join(json.dumps(r, sort_keys=True) + "\n" for r in new.values()))
        return len(new)

    def read(self, since: float = 0.0) -> list[CheckRec]:
        return [r for r in self._rows() if float(r.get("end") or r.get("start") or 0) >= since]

    def keys(self) -> set[str]:
        return {r["key"] for r in self._rows()}


def read_texts(dirs: list[str], name: re.Pattern[str]) -> list[tuple[str, str, float]]:
    """(the first group of `name` in a file's name, its text, its mtime) of each file under `dirs` whose name matches
    (the precheck logs of the laptop: an entry's `<id>.log`, a scratchpad's `agentctl-precheck-<id>.log`)."""
    out = []
    for d in dirs:
        for path in sorted(glob.glob(os.path.join(glob.escape(d), "*"))):
            m = name.match(os.path.basename(path))
            if m:
                with open(path, errors="replace") as f:
                    out.append((m.group(1), f.read(), os.path.getmtime(path)))
    return out


class FileShippedKeys:
    """The keys of the events already stored, one a line in <state root>/checkstats/shipped.keys (append-only; a repeated key is harmless)."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or state_root("checkstats", "shipped.keys")

    def read(self) -> set[str]:
        if not os.path.exists(self.path):
            return set()
        with open(self.path) as f:
            return {line.rstrip("\n") for line in f if line.strip()}

    def add(self, keys: Iterable[str]) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with FileLock(self.path + ".lock"):
            with open(self.path, "a") as f:
                f.write("".join(k + "\n" for k in keys))


class FileShipLag:
    """The shipping lag note, <state root>/checkstats/ship-lag.json (read by `status`; written by every ship call)."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or state_root("checkstats", "ship-lag.json")

    def read(self) -> dict[str, Any]:
        got = read_record(self.path, {})
        return got if isinstance(got, dict) else {}

    def write(self, state: dict[str, Any]) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        write_json(self.path, state)
