# agentctl, part `cpusamplefiles`: the CPU sampler's files: its records (appended, rotated) and its last pass's CPU seconds
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import json
import os
from contextlib import suppress
from typing import Any, Iterable

from agentctl.govpool import gov_dir_path
from agentctl.statefile import read_record, write_json

ROTATE_BYTES = 16 * 1024 * 1024  # past it the records file becomes <file>.1, the older one dropped: about five days kept


def samples_path() -> str:
    return os.path.join(gov_dir_path(), "cpu-samples.jsonl")


def state_path() -> str:
    return os.path.join(gov_dir_path(), "cpu-sample-state.json")


def read_sample_state() -> dict[str, Any]:
    """The last pass's time and each process's CPU seconds then ({} before the first)."""
    return read_record(state_path()) or {}


def write_sample_state(state: dict[str, Any]) -> None:
    write_json(state_path(), state, indent=None)


def append_sample(path: str, rec: dict[str, Any]) -> None:
    """Append one record; past ROTATE_BYTES the file becomes <path>.1 (the older one dropped) first."""
    with suppress(FileNotFoundError):
        if os.path.getsize(path) >= ROTATE_BYTES:
            os.replace(path, path + ".1")
    with open(path, "a") as f:
        f.write(json.dumps(rec, separators=(",", ":")) + "\n")


def sample_lines(paths: Iterable[str]) -> list[str]:
    """Every line of the record files that exist, in the order given (the rotated one first)."""
    out: list[str] = []
    for path in paths:
        with suppress(OSError), open(path) as f:
            out.extend(f)
    return out
