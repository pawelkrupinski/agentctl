# agentctl, part `boundedfetch`: `git fetch` for an unattended run: bounded, never prompting, a slow transfer given up
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import subprocess
from typing import Sequence
from agentctl.procrunner import process_runner
from agentctl.tickknobs import knob_fetch_timeout
from agentctl.core import remote
from agentctl.gitenv import unattended_fetch_env


def bounded_fetch(repo: str, *extra: str, refs: Sequence[str] = ()) -> bool | str:
    """`git fetch <remote>` for an unattended run (maintain's sweep): bounded, ssh keepalives on, never prompting. True,
    or why not (2026-10-27: the remote's ssh accepted the connection and never answered, and the first maintain pass hung
    in the sweep's fetch). Every remote here is https, where the ssh keepalives do nothing: a transfer under 1 KB/s for
    30 s is given up (http.lowSpeed*), so a lossy uplink (2026-11-22 03:28Z, 40% loss) never waits out the whole bound."""
    env = unattended_fetch_env()
    try:
        r = process_runner().run(["git", "-C", repo, "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=30", "fetch", "--quiet", *extra, remote(), *refs], capture_output=True, text=True, env=env,
                           timeout=knob_fetch_timeout(), stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return f"timed out after {int(knob_fetch_timeout())} s"
    return True if r.returncode == 0 else (r.stderr.strip().splitlines() or ["exit %d" % r.returncode])[-1][:160]
