# agentctl, part `envcheck`: the checks of `env --check`: sbt, the vault, the tunnels and gh each report what is there and what is missing
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.forgeapi import GH_CLI
from agentctl.tunnel import tunnel_ports
from agentctl.storestate import port_open
from agentctl.netwatch import TUNNEL_LABEL
from agentctl.core import git
from agentctl.repos import movies_repo_path


def which_in(env: Any, cmd: str) -> str | None:
    """The executable `cmd` on env's PATH, or None."""
    for d in env["PATH"].split(":"):
        p = os.path.join(d, cmd)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def check_sbt(env: Any) -> tuple[list[str], list[str]]:
    """(report, problems) of the sbt check."""
    sbt = which_in(env, "sbt")
    return ([f"sbt: {sbt}"], []) if sbt else ([], ["sbt: NOT FOUND (install sdkman sbt)"])


def check_vault(ns: str, st: str) -> tuple[list[str], list[str]]:
    """(report, problems) of the vault check, st being vault_state(ns)."""
    note = ", not needed (this fixer's credentials are in its environment)" if st == "locked" else ""
    line = f"vault {ns}: {st}{note}"
    return ([line], []) if st in ("unlocked", "locked") else ([], [line])


def check_tunnels() -> tuple[list[str], list[str]]:
    """(report, problems) of the tunnel check: every tunnel port open, else the fix."""
    report, problems = [], []
    for port, what in tunnel_ports():
        ok = port_open(port)
        (report if ok else problems).append(f"tunnel localhost:{port} ({what}): {'open' if ok else 'REFUSED'}")
    if problems:
        problems.append(f"  the processor's tunnel watch restarts {TUNNEL_LABEL} by itself (`agentctl status` says when it "
                        "gave up); ~/Library/Logs/forgejo-tunnel.log says why ssh stopped")
    return report, problems


def check_github(env: Any) -> tuple[list[str], list[str]]:
    """(report, problems) of the github check (gh's own auth)."""
    gh = (GH_CLI if os.path.isabs(GH_CLI) and os.access(GH_CLI, os.X_OK) else None) or which_in(env, GH_CLI)
    return ([f"github: gh {gh}"], []) if gh else ([], [f"github: gh MISSING ({GH_CLI})"])


def print_env_checks(checks: list[tuple[list[str], list[str]]]) -> int:
    """Prints each check's report (`ok`) then every problem (`FAIL`): 1 when any check had one."""
    for report, _ in checks:
        for line in report:
            print(f"ok   {line}")
    problems = [line for _, probs in checks for line in probs]
    for line in problems:
        print(f"FAIL {line}")
    return 1 if problems else 0


def vault_ns_of(place: str, movies_clone: str) -> str:
    """The vault a session at `place` (its main clone, or the directory itself outside git) unlocks: movies' inside the
    movies clone, bitcashier's anywhere else."""
    movies = os.path.realpath(movies_clone)
    real = os.path.realpath(place)
    return "movies" if real == movies or real.startswith(movies + os.sep) else "bitcashier"


# A WORKTREE'S VAULT IS ITS CLONE'S (2026-12-20): movies' worktrees live on the no-log volume (/Volumes/kinowo-cache/
# worktrees, 2026-12-06), outside ~/projects/movies, and the cwd's path alone sent every env there to the bitcashier vault.
def default_ns() -> str:
    cwd = os.getcwd()
    r = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False)
    common = r.stdout.strip() if r.returncode == 0 else ""
    place = (os.path.dirname(common) if os.path.basename(common) == ".git" else common) if common else cwd
    return vault_ns_of(place, movies_repo_path())
