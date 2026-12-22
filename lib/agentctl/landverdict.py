# agentctl, part `landverdict`: `agentctl land`'s proven push and its verdicts
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from argparse import Namespace
from typing import Any
from agentctl.core import print_error, remote
from agentctl.networksignatures import TRANSIENT_PUSH, is_transient_network
from agentctl.netretry import net_run
from agentctl.ports import ItemStore, RunsReader
from agentctl.onmain import landed_state
from agentctl.lander import lander_note_direct
from agentctl.landpatterns import LAND_RETRIES, RACE, REDGATE
from agentctl.landrun import tool_env
from agentctl.landnotlanded import refused, stalled


LAND_FETCH_TIMEOUT = 120  # s: one fetch of main proving a push (net_run tries it again through a blip)


def proven_push(repo: str, head: str, main_ref: str, log_path: str, a: Namespace, store: ItemStore) -> int:
    """A push that exited 0, proven on main by a fetch (net_run: through a blip): LANDED (0), NOT LANDED (1) -- or,
    the fetch still failing the network's way, UNKNOWN (2): the network's, never NOT LANDED for a change on main."""
    f = net_run("git fetch main", ["git", "fetch", "--quiet", remote(), "main"], cwd=repo, capture_output=True,
                text=True, env=tool_env(), timeout=LAND_FETCH_TIMEOUT)
    if f.returncode != 0 and is_transient_network(f"{f.stderr}\n{f.stdout}"):
        print(f"UNKNOWN: {head[:10]} was pushed (the push exited 0) but {remote()}/main could not be fetched to prove "
              f"it -- the network's ({(f.stderr or f.stdout).strip()[-160:]}), not the change's; `git fetch "
              f"{remote()} main` later shows it; see {log_path}", flush=True)
        return 2
    state = landed_state(repo, main_ref, head)
    if state.landed:
        print(f"LANDED {head}" + ("" if state.how == "ancestor" else f" ({state.how})"), flush=True)
        a.landed_sha = head
        lander_note_direct(store, repo, head, getattr(a, "lander_keys", None))
        return 0
    # unknown (git cannot compare) reads as not landed here: the push's own rc is no proof, and the entry stays for a look
    print(f"NOT LANDED: the push exited 0 but {head[:10]} is not on {remote()}/main after a fetch; see {log_path}")
    return 1


PUSH_AGAIN = "push again"  # push_verdict: the push lost a race or failed remote-side; land_loop syncs and pushes again


def push_verdict(repo: str, head: str, main_ref: Any, log_path: Any, a: Any, clock: Any, store: Any, attempt: Any, rc: Any, out: Any, *, missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader) -> Any:
    """land's exit code for the push that ended rc with `out` -- or PUSH_AGAIN (after a pause) when a race or the
    remote's own fault leaves attempts."""
    if rc is None:
        return stalled("push (git push and its pre-push hook)", out, log_path)
    if rc == 0:
        return proven_push(repo, head, main_ref, log_path, a, store)
    return push_refused_verdict(repo, log_path, clock, store, attempt, out, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs)


def push_refused_verdict(repo: str, log_path: Any, clock: Any, store: Any, attempt: Any, out: Any, *, missing_row_said: set[str], never_green_at: dict[Any, Any], retired: dict[Any, Any], runs: RunsReader) -> Any:
    """land's exit code for a push that failed with `out` -- PUSH_AGAIN (after a pause) when a race or the remote's own
    fault leaves attempts, else refused."""
    race = RACE.search(out)
    if race and attempt < LAND_RETRIES:
        print_error(f"push race ({race.group(0)}): refetch, rebase, retry")
        clock.sleep(min(30, 2 + 3 * attempt))
        return PUSH_AGAIN
    if race and not REDGATE.search(out):
        print(f"NOT LANDED: still racing after {LAND_RETRIES} retries ({race.group(0)}); try again shortly.")
        return 1
    remote_fault = TRANSIENT_PUSH.search(out or "")
    if remote_fault and attempt < LAND_RETRIES:  # the remote's (or the network's) fault: retried, never the change's
        print_error(f"push failed remote-side ({remote_fault.group(0)}): retry")
        clock.sleep(min(60, 5 + 10 * attempt))
        return PUSH_AGAIN
    return refused(store, repo, out, log_path, f"the push failed remote-side ({remote_fault.group(0)}), {LAND_RETRIES} "
                   "times: the forge's fault, not the change's -- land again later" if remote_fault else
                   "the push failed (pre-push hook or remote)", clock=clock, missing_row_said=missing_row_said, never_green_at=never_green_at, retired=retired, runs=runs)
