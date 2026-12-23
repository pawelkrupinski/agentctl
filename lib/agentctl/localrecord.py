# agentctl, part `localrecord`: what a local recheck of main found: the hook's baseline output, the local red noted, the recheck applied, main cleared
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any, Callable, Collection, Mapping
from agentctl.statefile import write_json
from agentctl.timefmt import iso_at
from agentctl.core import remote
from agentctl.paths import reds_dir
from agentctl.hookoutput import check_failures, check_passes
from agentctl.redunits import local_red
from agentctl.locallock import local_lock
from agentctl.localbaselineout import write_baseline_out


def note_local_red(main: str, fails: Mapping[str, Collection[str]], passes: Collection[str], now: float) -> None:
    """Keep reds/local.json: the checks failing on plain origin/main (added), those seen passing (cleared)."""
    with local_lock():
        rec = local_red()
        checks = rec.get("checks") or {}
        for c in passes:
            checks.pop(c, None)
        for c, lines in fails.items():
            old = checks.get(c) or {"since": iso_at(now), "first_main": main}
            checks[c] = {**old, "lines": sorted(lines)[:20], "main": main}
        rec.update(checks=checks, main=main, at=iso_at(now))
        if checks:
            write_json(reds_dir("local.json"), rec)
        elif os.path.exists(reds_dir("local.json")):
            os.unlink(reds_dir("local.json"))


def apply_local_recheck(main: str, rc: Any, out: Any, cleared: Callable[[], Any], now: float) -> Any:
    """Record a recheck's outcome (also what land's passing dry run does): still failing -> re-keyed to main; passed ->
    `cleared` (localleftovers.local_cleared: released, FIX OK told)."""
    failing = dict(local_red().get("checks") or {})
    passes = check_passes(out)
    fails = check_failures(out) if rc else {}
    for c, v in failing.items():  # neither seen passing nor failing (not run): still the old failure, on the new main
        if c not in passes and c not in fails:
            fails[c] = set(v.get("lines") or [])
    write_baseline_out(main, out)
    note_local_red(main, fails, passes, now)
    if os.path.exists(reds_dir("local.json")):
        return [f"local checks still fail on {remote()}/main {main[:10]}: {', '.join(sorted(fails))}"]
    return cleared()


