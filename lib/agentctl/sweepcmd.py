# agentctl, part `sweepcmd`: `agentctl sweep`: each repo swept, the sbt servers reaped, the report written under the state root
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import contextlib
import datetime as dt
import argparse
from agentctl.timefmt import iso_at
from agentctl.govknobs import SBT_STALL_MIN, knob_sbt_reap
from agentctl.core import HOME
from agentctl.paths import state_root
import io
from agentctl.maint import cmd_orphans
from agentctl.cleanup import sweep_repo
from agentctl.caches import MainLooks
from agentctl.ports import ItemStore, RunsReader
from agentctl.machine import MachineProbe


# ---------------------------------------------------------------- the lifecycle closes itself
# The owner (2026-10-26): after WATCH OK, land removes the worktree it ran from and its branch -- only when proven merged
# (git cherry shows nothing of its own left, the tree clean) and never the root checkout or a tree another process is
# in; and a daily `agentctl sweep` reports what is unmerged and idle, deleting only remote branches proven merged.
SWEEP_IDLE_DAYS = 3


SWEEP_DIR = None  # a test's override; else sweep_dir(): under the state root, resolved at each use


def sweep_dir():
    return SWEEP_DIR or state_root("sweep")


SWEEP_REPOS = [os.path.join(HOME, "projects", "movies")]


def cmd_sweep(a: argparse.Namespace, store: ItemStore, machine: MachineProbe, *, looks: MainLooks, runs: RunsReader):
    now = store.clock()
    repos = [os.path.abspath(os.path.expanduser(r)) for r in (a.repo or SWEEP_REPOS)]
    out = [f"agentctl sweep {iso_at(now)}{' (DRY RUN)' if a.dry_run else ''}: unmerged and idle > {a.idle_days} d is listed, "
           "never deleted; remote branches proven merged into main are deleted (standing OK)"]
    rc = 0
    for repo in repos:
        try:
            sweep_repo(repo, a.idle_days, a.dry_run, out, store, looks=looks, runs=runs)
        except RuntimeError as e:
            out.append(f"== {os.path.basename(repo)}: {e}")
            rc = 1
    reaped = io.StringIO()
    if knob_sbt_reap() != "0":  # the tests never reap this machine's servers
        with contextlib.redirect_stdout(reaped):
            cmd_orphans(argparse.Namespace(kill=not a.dry_run, sbt_only=True), machine, now)
    out.append("== sbt servers (a gone worktree, an orphaned serving command, a running command with no CPU for "
               f"{SBT_STALL_MIN} min){'' if not a.dry_run else ': not reaped (DRY RUN)'}")
    out += ["  " + l for l in reaped.getvalue().splitlines()]
    text = "\n".join(out)
    print(text)
    if not a.no_report:
        os.makedirs(sweep_dir(), exist_ok=True)
        with open(os.path.join(sweep_dir(), dt.date.fromtimestamp(store.clock()).isoformat() + ".txt"), "w") as f:
            f.write(text + "\n")
    return rc
