# agentctl, part `tickcmd`: `agentctl tick`: the processor as a command, its server boot and clean stop
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import signal
from typing import Any, Callable
from agentctl.conditionregistry import ConditionRegistry
from agentctl.core import git, git_ok, host_role
from agentctl.procs import safe_cwd
from agentctl.sdnotify import SD_READY, sd_notify
from agentctl.repos import movies_repo_path
from agentctl.processorloop import TICK_STOP
from agentctl.cloneheal import ensure_server_clone
from agentctl.ports import InboxSink


def cmd_tick(a: argparse.Namespace, store: Any, registry: ConditionRegistry, ran_at: dict[str, float],
             waiting: Callable[[argparse.Namespace], int], *, inbox: InboxSink) -> int:
    """`agentctl tick`: the processor (the reconciler's loop of ticks); `tick service install|uninstall|status`: it as the
    launchd agent. waiting: the `waiting` command it runs as (the processor's loop, or the service's actions)."""
    if host_role() == "server":  # ci-runner: its own clone, systemd's notify protocol, a clean stop between ticks
        repo = ensure_server_clone(a.repo, store, registry, ran_at, inbox=inbox)
        signal.signal(signal.SIGTERM, lambda *_: TICK_STOP.__setitem__(0, True))
        store.db().close()  # the database exists (its schema) before systemd hears READY
        sd_notify("READY=1")
        SD_READY[0] = True
    else:
        repo = a.repo or (git(safe_cwd(), "rev-parse", "--show-toplevel", check=False).stdout.strip()
                          if git_ok(safe_cwd(), "rev-parse", "--show-toplevel") else movies_repo_path())
    w = argparse.Namespace(wcmd="service" if a.tcmd == "service" else "run", repo=repo, once=a.once, service=not a.once,
                           action=a.action)
    if a.tcmd == "service" and not a.action:
        print("usage: agentctl tick service install|uninstall|status")
        return 2
    return waiting(w)
