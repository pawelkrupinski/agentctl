# agentctl, part `landbaselinecache`: the known-red baseline's cached record
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from contextlib import suppress
from typing import Any
from agentctl.paths import reds_dir
from agentctl.localbaselineout import write_baseline_out


def baseline_cached(rec: Any, main: Any) -> Any:
    """{check: lines} of a cached baseline record; one made under another main with the same tree (main moved by a
    commit that left it alone) also gets this main's output file, which the hook looks up by its sha (2c7673)."""
    if rec.get("main") and rec["main"] != main:
        with suppress(OSError, IndexError):
            with open(reds_dir("baseline-out", rec["main"])) as f:
                old = f.read().split("\n", 1)[1]
            if not os.path.exists(reds_dir("baseline-out", main)):
                write_baseline_out(main, old)
    return {k: set(v) for k, v in rec["fails"].items()}
