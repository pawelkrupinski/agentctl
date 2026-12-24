# agentctl, part `tools`: env (the exports, the vault, the java check, the rest in envcheck), the state note, the retired queue command.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
import os
import re
import subprocess
import sys
from typing import Any, Mapping
from agentctl.procrunner import process_runner
from agentctl.timefmt import iso_at
from agentctl.storeknobs import knob_store_token
from agentctl.redknobs import knob_red_fixer
from agentctl.core import HOME, print_error
from agentctl.paths import scratch
from agentctl.storetoken import secrets_bin
from agentctl.envcheck import check_github, check_sbt, check_tunnels, check_vault, default_ns, print_env_checks, which_in
from agentctl.landrun import SDKMAN_BINS, tool_env


# ---------------------------------------------------------------- queue (retired)
QUEUE_RETIRED = """NOT QUEUED: the merge queue is RETIRED (2026-10-26). There is no pre-merge CI left to batch: the landing check
is no merge requirement any more. Land every change -- identity changes included -- with `~/bin/agentctl land` (Bash
run_in_background=true): it queues the change at once, and the reconciler checks it (the basic checks plus the identity
area tests your paths select; the page tests run after landing, on Main) and pushes it. While main is red, a production change waits and lands with the batch
once main is green (`agentctl land status`)."""


def cmd_queue_retired(a: argparse.Namespace) -> int:
    print(QUEUE_RETIRED)
    return 2


def vault_state(ns: str) -> str:
    """'unlocked', 'locked' or 'unknown: <why>' -- `secrets status` only; never unlock, never read a value."""
    try:
        r = process_runner().run([secrets_bin() or "secrets", "status", ns], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return "unknown: no `secrets` command"
    except subprocess.TimeoutExpired:
        return "unknown: `secrets status` timed out"
    return vault_status(r.stdout, r.stderr)


def vault_status(stdout: str, stderr: str) -> str:
    """`secrets status`'s answer as 'unlocked', 'locked' (a line that says locked and not unlocked) or 'unknown: <why>'."""
    out = stdout.strip()
    if out in ("unlocked", "locked"):
        return out
    return "locked" if "locked" in out and "unlocked" not in out else f"unknown: {out or stderr.strip()[:80]}"


def locked_line(ns: str) -> str:
    return f"vault {ns} locked: ask the user to run `! secrets unlock {ns}`"


def export_lines() -> list[str]:
    jh = f"{HOME}/.sdkman/candidates/java/current"
    return exports_of([b for b in SDKMAN_BINS if os.path.isdir(b)], jh if os.path.isdir(jh) else None)


def exports_of(bins: list[str], java_home: str | None) -> list[str]:
    """The `env --print` lines: PATH with the sdkman `bins` that exist, JAVA_HOME when there is one, AGENTCTL_ENV."""
    lines: list[str] = []
    if bins:
        lines.append(f'export PATH="{":".join(bins)}:$PATH"')
    if java_home:
        lines.append(f'export JAVA_HOME="{java_home}"')
    lines.append('export AGENTCTL_ENV=1')
    return lines


# A FIXER HOLDING ITS CREDENTIALS NEEDS NO VAULT (2026-11-22, Tool self-tests #480: the outside-gate owner had its fix
# committed -- unsigned since 83063bb -- and ended BLOCKED ON OWNER [vault] because `env --check` refused on the locked
# movies vault). fixer_env hands a fixer agentctl's credential in its environment (the store token; the repo's own):
# land and every agentctl call use it, so a locked vault is said, never a refusal. A fix that needs a secret of its own
# (`secrets run movies <KEY> -- ...`) still meets the vault there, and asks then.
def vault_not_needed() -> bool:
    """This process is an agentctl fixer that already holds its credentials (fixer_env)."""
    return bool(knob_red_fixer() and knob_store_token())


def env_print(ns: str) -> int:
    """`env --print`: the export lines, then the vault's one line on stderr when it stops this session."""
    print("\n".join(export_lines()))
    said, code = vault_report(ns, vault_state(ns), vault_not_needed())
    if said:
        print(said, file=sys.stderr)
    return code


def vault_report(ns: str, state: str, not_needed: bool) -> tuple[str | None, int]:
    """(the line to say on stderr, the exit code) for vault `ns` in `state`; `not_needed`: a fixer holding its credentials."""
    if state == "locked" and not_needed:
        return (f"vault {ns} locked, not needed: this fixer's credentials are in its environment (a secret its fix "
                f"needs, `secrets run {ns} ...`, asks then)"), 0
    if state != "unlocked":
        return (locked_line(ns) if state == "locked" else f"vault {ns} {state}"), 1
    return None, 0


def cmd_env(a: argparse.Namespace) -> int:
    ns = a.ns or default_ns()
    if not a.check:
        return env_print(ns)
    env = tool_env()
    st = vault_state(ns)
    if st == "locked" and not vault_not_needed():
        print(locked_line(ns))
        return 1
    checks = [check_sbt(env), check_java(env), check_vault(ns, st), check_tunnels(), check_github(env)]
    return print_env_checks(checks)


# ---------------------------------------------------------------- state
TEMPLATE = """# State: {topic}
updated: {ts}
repo:
branch:
worktree:
commits:
run ids:
waiting on:
next step:
notes:
"""


def set_field(text: str, field: str, value: str, append: bool) -> str:
    """text with `field: value` set (appended, comma-separated, to a non-empty value when `append`); a missing field is
    added at the end."""
    m = re.search(rf"^{re.escape(field)}:[ \t]*(.*)$", text, re.M)
    if not m:
        return text.rstrip("\n") + f"\n{field}: {value}\n"
    old = m.group(1).strip()
    new = f"{old}, {value}" if append and old else value
    return text[: m.start()] + f"{field}: {new}" + text[m.end():]


def edited_state(text: str, specs: list[tuple[str, bool]], stamp: str) -> str:
    """The state note `text` with each `field=value` spec set (appended to, when its flag is set) and `updated:` restamped."""
    for spec, append in specs:
        field, _, value = spec.partition("=")
        text = set_field(text, field.strip(), value, append)
    return re.sub(r"^updated:.*$", f"updated: {stamp}", text, count=1, flags=re.M)


def cmd_state(a: argparse.Namespace, now: float) -> int:
    stamp = iso_at(now)
    path = os.path.join(scratch(), f"state-{a.topic}.md")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(TEMPLATE.format(topic=a.topic, ts=stamp))
        print_error(f"created {path}")
    text = open(path).read()
    specs = [(s, False) for s in a.set or []] + [(s, True) for s in a.add or []]
    if specs:
        text = edited_state(text, specs, stamp)
        with open(path, "w") as f:
            f.write(text)
    print(f"# {path}")
    print(text, end="")
    return 0


def _java_binary(env: Mapping[str, str]) -> str | None:
    """The java of JAVA_HOME, else the one on env's PATH."""
    return os.path.join(env["JAVA_HOME"], "bin", "java") if env.get("JAVA_HOME") else which_in(env, "java")


def check_java(env: Any) -> tuple[list[str], list[str]]:
    """(report, problems) of the java check: a java that runs `-version`."""
    java = _java_binary(env)
    jv = process_runner().run([java, "-version"], capture_output=True, text=True, timeout=30) if java else None
    return java_verdict(java, jv.returncode if jv else None, (jv.stderr or jv.stdout) if jv else "")


def java_verdict(java: str | None, returncode: int | None, output: str) -> tuple[list[str], list[str]]:
    """(report, problems) of the java check for `java` (None: none on PATH) whose `-version` exited `returncode` (None: not
    run) printing `output`."""
    if returncode == 0:
        return [f"java: {output.splitlines()[0]}"], []
    return [], [f"java: no java that runs ({java or 'none on PATH'})"]
