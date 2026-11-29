# agentctl, part `envcheck`: the checks of `env --check`: sbt, java, the vault, the tunnels and gh each report what is there and what is missing
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.procrunner import process_runner
from agentctl.forgeapi import GH_CLI
from agentctl.tunnel import tunnel_ports
from agentctl.storestate import port_open
from agentctl.netwatch import TUNNEL_LABEL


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


def check_java(env: Any) -> tuple[list[str], list[str]]:
    """(report, problems) of the java check: a java that runs `-version`."""
    java = os.path.join(env["JAVA_HOME"], "bin", "java") if env.get("JAVA_HOME") else which_in(env, "java")
    jv = process_runner().run([java, "-version"], capture_output=True, text=True, timeout=30) if java else None
    if jv and jv.returncode == 0:
        return [f"java: {(jv.stderr or jv.stdout).splitlines()[0]}"], []
    return [], [f"java: no java that runs ({java or 'none on PATH'})"]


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
        problems.append(f"  fix: launchctl kickstart -k gui/$(id -u)/{TUNNEL_LABEL}")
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
