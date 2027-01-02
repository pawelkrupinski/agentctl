# agentctl, part `syncmaintenance`: the laptop's sync steps that keep the machine: the network and tunnel watches, the red status snapshot, upkeep, the root checkout, ~/bin following green, recovery
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Callable
from agentctl.cpusample import cpu_sample_pass
from agentctl.core import print_errors, run_bounded
from agentctl.upkeep import maybe_upkeep
from agentctl.recovery import maybe_recovery_tick
from agentctl.netwatch import network_watch
from agentctl.syncworktrees import root_checkout_ff
from agentctl.tunnelwatch import tunnel_watch
from agentctl.ports import CheckoutRepo, InboxSink, RunsReader
from agentctl.binfollowstep import bin_follow


def maintenance_steps(repo: str, store: Any, registry: Any, now: Callable[[], float], machine: Any, *, runs: RunsReader, live: CheckoutRepo | None, ran_at: dict[str, float],
                      threads: dict[str, Any], route_seen: dict[str, Any],
                      snapshot: Callable[[], Any], inbox: InboxSink) -> list[tuple[str, Callable[[], Any]]]:
    """The network and tunnel watches (`route_seen`), the red status snapshot (`snapshot`, bounded to a second), upkeep,
    the root checkout followed to main, ~/bin followed to green (`live`: its checkout, `runs`: tests.yml's), and the recovery registry's tick; `threads`: the process's bounded threads."""
    return [("network watch", lambda: network_watch(store, route_seen, inbox=inbox)), ("tunnel probe", lambda: tunnel_watch(store, now(), inbox=inbox)),
            ("red status snapshot", lambda: run_bounded("red status snapshot", snapshot, 1, threads)),
            ("upkeep", lambda: print_errors(maybe_upkeep(store, now(), machine=machine, ran_at=ran_at, threads=threads, inbox=inbox), "upkeep: ")),
            ("root checkout", lambda: print_errors(root_checkout_ff(repo))),
            ("bin follow", lambda: print_errors(bin_follow(live, runs, store, now(), ran_at, inbox=inbox))),
            ("recovery", lambda: maybe_recovery_tick(store, registry, now(), ran_at, inbox=inbox)),
            ("cpu sample", lambda: run_bounded("cpu sample", lambda: cpu_sample_pass(machine, now()), 1, threads))]
