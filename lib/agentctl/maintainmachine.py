# agentctl, part `maintainmachine`: the maintain sections that tend this machine: the reap, the logs rotated, the worktrees kept out of Spotlight, the iOS simulators
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any
import argparse
from agentctl.machine import MachineProbe
from agentctl.logrotate import rotate_logs
from agentctl.maint import cmd_orphans, spotlight_exclude
from agentctl.maintainsimulators import ios_simulator_sweep
from agentctl.maintainguard import guarded
from agentctl.ports import InboxSink


def reap_section(a: Any, store: Any, machine: MachineProbe) -> None:
    print("== reap")
    cmd_orphans(argparse.Namespace(kill=not a.dry_run, safe=True), machine, store.clock())


def logs_section(a: Any, store: Any, machine: MachineProbe) -> None:
    print("== logs")
    rotated = [] if a.dry_run else rotate_logs()
    for line in rotated or ["(dry run)" if a.dry_run else "none over the size"]:
        print(f"  {line}")


def spotlight_section(a: Any, store: Any, machine: MachineProbe) -> None:
    def mark() -> None:
        marked = [] if a.dry_run else spotlight_exclude(None, machine.process_cwds)
        print(f"  marked {len(marked)} tree(s) never to index" if marked else "  every worktree marked")
    print("== spotlight")
    guarded("mark", mark)


def ios_section(a: Any, store: Any, machine: MachineProbe, *, inbox: InboxSink) -> None:
    print("== ios simulators")
    guarded("sweep", lambda: ios_simulator_sweep(dry_run=a.dry_run, inbox=inbox))
