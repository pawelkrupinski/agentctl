# agentctl, part `hookevent`: THE LEAF the Claude Code guards (claude-hooks/) read their event through: the JSON on stdin
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.
# An `adapter` row of quality/design-rules.tsv (files clock): the guards decide over the dict this module reads.

"""THE HOOK EVENT: the JSON Claude Code writes on a hook's stdin, read for a bounded time.

  read_event(seconds)   the event as a dict; {} from a terminal (a hook run by hand never waits on the tty), from a
                        writer that sends nothing within `seconds`, and from JSON that is not an object

A malformed document raises ValueError: the guard's own `except Exception` decides (every guard allows).
Ported from movies' scripts/lib/cli/hook_event.py (2026-12-29)."""
from __future__ import annotations

import json
import os
import select
import sys
import time
from typing import Any, Dict, Optional, cast

DEFAULT_SECONDS = 3.0


def read_bytes(fd: int, seconds: float) -> Optional[bytes]:
    """Everything the writer sends until it closes, or None when it has not finished within `seconds`."""
    data, end = b"", time.monotonic() + seconds  # wall: the stdin read's own stopwatch bound, no time of day
    while True:
        left = end - time.monotonic()  # wall: the same stopwatch
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            return None
        chunk = os.read(fd, 65536)
        if not chunk:
            return data
        data += chunk


def read_event(seconds: float = DEFAULT_SECONDS, fd: int = -1) -> Dict[str, Any]:
    """`fd` is the descriptor to read: stdin's (a terminal is never read) when negative."""
    if fd < 0:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        fd = sys.stdin.fileno()
    data = read_bytes(fd, seconds)
    event: Any = json.loads(data or b"{}") if data is not None else {}
    return cast(Dict[str, Any], event) if isinstance(event, dict) else {}
