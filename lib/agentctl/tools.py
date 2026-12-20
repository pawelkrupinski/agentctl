# agentctl, part `tools`: env (the exports, the vault, the java check, the rest in envcheck), the state note, the retired queue command.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import re
import subprocess
import sys
from typing import Any
from agentctl.procrunner import process_runner
from agentctl.timefmt import ts
from agentctl.storeknobs import knob_store_token
from agentctl.redknobs import knob_red_fixer
from agentctl.core import HOME, git, print_error
from agentctl.repos import movies_repo_path
from agentctl.paths import scratch
from agentctl.storetoken import secrets_bin
from agentctl.envcheck import check_github, check_sbt, check_tunnels, check_vault, print_env_checks, which_in
from agentctl.landrun import SDKMAN_BINS, tool_env


# ---------------------------------------------------------------- queue (retired)
QUEUE_RETIRED = """NOT QUEUED: the merge queue is RETIRED (2026-10-26). There is no pre-merge CI left to batch: the landing check
is no merge requirement any more. Land every change -- identity changes included -- with `~/bin/agentctl land` (Bash
run_in_background=true): it queues the change at once, and the reconciler checks it (the basic checks plus the identity
area tests your paths select; the page tests run after landing, on Main) and pushes it. While main is red, a production change waits and lands with the batch
once main is green (`agentctl land status`)."""


def cmd_queue_retired(a):
    print(QUEUE_RETIRED)
    return 2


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


def vault_state(ns):
    """'unlocked', 'locked' or 'unknown: <why>' -- `secrets status` only; never unlock, never read a value."""
    try:
        r = process_runner().run([secrets_bin() or "secrets", "status", ns], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return "unknown: no `secrets` command"
    except subprocess.TimeoutExpired:
        return "unknown: `secrets status` timed out"
    out = r.stdout.strip()
    return out if out in ("unlocked", "locked") else ("locked" if "locked" in out and "unlocked" not in out else f"unknown: {out or r.stderr.strip()[:80]}")


def locked_line(ns):
    return f"vault {ns} locked: ask the user to run `! secrets unlock {ns}`"


def export_lines():
    lines = []
    bins = [b for b in SDKMAN_BINS if os.path.isdir(b)]
    if bins:
        lines.append(f'export PATH="{":".join(bins)}:$PATH"')
    jh = f"{HOME}/.sdkman/candidates/java/current"
    if os.path.isdir(jh):
        lines.append(f'export JAVA_HOME="{jh}"')
    lines.append(f'export AGENTCTL_ENV=1')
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
    st = vault_state(ns)
    if st == "locked" and vault_not_needed():
        print(f"vault {ns} locked, not needed: this fixer's credentials are in its environment (a secret its fix "
              f"needs, `secrets run {ns} ...`, asks then)", file=sys.stderr)
        return 0
    if st != "unlocked":
        print(locked_line(ns) if st == "locked" else f"vault {ns} {st}", file=sys.stderr)
        return 1
    return 0


def cmd_env(a):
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


def cmd_state(a):
    path = os.path.join(scratch(), f"state-{a.topic}.md")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(TEMPLATE.format(topic=a.topic, ts=ts()))
        print_error(f"created {path}")
    text = open(path).read()
    specs = [(s, False) for s in a.set or []] + [(s, True) for s in a.add or []]
    for spec, append in specs:
        field, _, value = spec.partition("=")
        text = set_field(text, field.strip(), value, append)
    if specs:
        text = re.sub(r"^updated:.*$", f"updated: {ts()}", text, count=1, flags=re.M)
        with open(path, "w") as f:
            f.write(text)
    print(f"# {path}")
    print(text, end="")
    return 0


def check_java(env: Any) -> tuple[list[str], list[str]]:
    """(report, problems) of the java check: a java that runs `-version`."""
    java = os.path.join(env["JAVA_HOME"], "bin", "java") if env.get("JAVA_HOME") else which_in(env, "java")
    jv = process_runner().run([java, "-version"], capture_output=True, text=True, timeout=30) if java else None
    if jv and jv.returncode == 0:
        return [f"java: {(jv.stderr or jv.stdout).splitlines()[0]}"], []
    return [], [f"java: no java that runs ({java or 'none on PATH'})"]
