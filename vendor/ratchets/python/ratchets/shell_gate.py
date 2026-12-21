"""THE SHELL GATE: bash is MEASURED, to say when a script has outgrown shell (the owner, 2026-11-28: "bash gets migrated to python
whenever it gets complex enough"). Every tracked shell script under the registry's `shell-roots` (a `*.sh` / `*.bash`, or an
extension-less file with a shell shebang; a path matching `shell-skip` -- self-tests and fixtures -- is neither measured nor held)
is measured by `shell_measure`; what is past a limit is frozen in the registry's `shell-baseline` at today's value (it only falls):

  shell-lines           <file>            its code lines                      limit 150
  shell-decisions       <file>:<body>     a function's or the top level's     limit 10 (the cyclomatic limit)
  shell-function-lines  <file>:<function> a function's code lines             limit 50
  shell-nesting         <file>:<body>     its deepest block nest              limit 4 (a cognitive 1+2+3+4 = 10)

The limits are the registry's `shell-limits` (`kind=N` words; these are the defaults). A new script past a limit, or a frozen one
growing past its row, is refused: put the logic in a tool with a spec and keep the script a thin wrapper. A row added or raised, or a
limit raised, is refused whatever a commit says (no trailer admits one); a measured row below its baseline row is refused until
`update` records the fall. A case right as it stands is a dated row of the registry's `shell-exceptions` table (kind and key as the
measure writes them): it never reaches the baseline and is held to its row's limit instead. An unreadable measure is exit 2, never
a pass: no tracked script, fewer scripts than the baseline's `floor` row (`floor<TAB><baseline>:shell-scripts<TAB>N`), no baseline.

  python3 -m ratchets.shell_gate check|update [--root DIR] [--range A..B]... [--rows-out FILE]    exit 0 holds, 1 violation, 2 could not measure
  python3 -m ratchets.shell_gate rows [--root DIR]                                                every measured row, past a limit or not,
                                                                                                  `kind<TAB>key<TAB>value` on stdout, no judgement

`--rows-out FILE` writes every row past its limit, the excepted ones too, as `kind<TAB>key<TAB>value` (a consumer's own exception-table
check reads it)."""
from __future__ import annotations

import argparse
import os
import re
import sys
from typing import Callable, Dict, List, Optional, Pattern, Tuple

from ratchets import baseline_ratchet
from ratchets import config
from ratchets import gate_run
from ratchets import shell_measure
from ratchets import tool_git
from ratchets.checkout import Checkout

SCANNED = "shell-scripts"
KINDS = ("shell-lines", "shell-decisions", "shell-function-lines", "shell-nesting")
SHELL_SHEBANG = re.compile(r"^#!.*[/ ](ba|da|k|z)?sh( |$)")
HEADER = """# THE SHELL BASELINE (python3 -m ratchets.shell_gate update writes it; the `ratchets` CI job holds every push to it).
# Every shell script past a limit, frozen at today's value (the scripts that should move to Python first):
#   limit                 each kind's limit: a script without a row stays at or below it (a limit is never raised)
#   shell-lines           <file>, its code lines (blank and comment-only lines left out)
#   shell-decisions       <file>:<body>, the if / elif / loop / case arm / && / || of a function or of the top level (<top>)
#   shell-function-lines  <file>:<function>, its code lines
#   shell-nesting         <file>:<body>, its deepest nest of if / loop / case blocks
# A row may only fall (update records it, no trailer); a row added or raised is refused whatever a commit says;
# a case right as it stands is a dated row of the shell exception table. Self-tests and fixtures are not measured.
"""
HINT = "move the logic into a Python tool with a spec and keep the script a thin wrapper"


def limits_of(registry: config.Config) -> Dict[str, int]:
    """The registry's `shell-limits`: each kind's limit (ValueError for a word that is no `kind=N` of a known kind, or a kind missing)."""
    found: Dict[str, int] = {}
    for word in registry.setting("shell-limits").split():
        kind, _, number = word.partition("=")
        if kind not in KINDS or not number.isdigit() or kind in found:
            raise ValueError(f"setting shell-limits: {word!r} is not one `kind=N` of {', '.join(KINDS)}")
        found[kind] = int(number)
    missing = [kind for kind in KINDS if kind not in found]
    if missing:
        raise ValueError(f"setting shell-limits: no limit for {', '.join(missing)}")
    return found


def spec_for(registry: config.Config) -> baseline_ratchet.Spec:
    return baseline_ratchet.Spec(
        title="SHELL", tool="shell gate", baseline=registry.setting("shell-baseline"), header=HEADER, hint=HINT,
        update_command="python3 -m ratchets.shell_gate update", held_rows="rows past a limit", trailers={},
        held=lambda _: True, unadmitted=KINDS, exceptions=registry.setting("shell-exceptions"))


def is_candidate(path: str, skip: Pattern[str]) -> bool:
    """Whether a tracked path may be a shell script: a `.sh` / `.bash`, or a file with no extension, and no self-test or fixture."""
    name = os.path.basename(path)
    return not skip.search(path) and (name.endswith((".sh", ".bash")) or "." not in name)


def is_shell(path: str, text: str) -> bool:
    """A `.sh` / `.bash` is shell; any other candidate is when its first line is a `#!` naming a shell."""
    return path.endswith((".sh", ".bash")) or SHELL_SHEBANG.match(text.split("\n", 1)[0]) is not None


def read_text(checkout: Checkout, path: str) -> Optional[str]:
    """A file's text; None for what cannot be read as text (a link to nowhere, a binary with no extension)."""
    try:
        return checkout.files.read_text(path)
    except (OSError, UnicodeDecodeError):
        return None


def shell_scripts(git: tool_git.Git, checkout: Checkout) -> Dict[str, str]:
    """Every tracked shell script under `shell-roots` that is no self-test or fixture, path -> text. ValueError when the registry names
    no root (nothing would be measured)."""
    registry = checkout.registry
    roots = registry.setting("shell-roots").split()
    if not roots:
        raise ValueError("no `setting shell-roots` in the registry: the gate would measure nothing")
    skip = re.compile(registry.setting("shell-skip"))
    listed = (git.out("ls-files", "-z", "--", *roots) or "").split("\0")
    found: Dict[str, str] = {}
    for path in sorted(set(listed)):
        text = read_text(checkout, path) if path and is_candidate(path, skip) else None
        if text is not None and is_shell(path, text):
            found[path] = text
    return found


def measured_rows(scripts: Dict[str, str]) -> List[Tuple[str, str, int]]:
    """Every row of every script, past a limit or not."""
    return [row for path, text in scripts.items() for row in shell_measure.rows(path, text)]


def past_limits(rows: List[Tuple[str, str, int]], limits: Dict[str, int]) -> List[gate_run.Row]:
    """The limit rows, then every measured row past its kind's limit (the rows a baseline may freeze)."""
    return [("limit", kind, float(limit)) for kind, limit in limits.items()] + [
        (kind, key, float(value)) for kind, key, value in rows if value > limits[kind]]


def rows_text(rows: List[gate_run.Row]) -> str:
    """The rows past a limit as `kind<TAB>key<TAB>value` lines; a comment line when none is (an empty file reads as missing)."""
    lines = [f"{kind}\t{key}\t{baseline_ratchet.show(value)}\n" for kind, key, value in rows if kind != "limit"]
    return "".join(lines) or "# shell gate: no row past a limit\n"


def say_rows(scripts: Dict[str, str]) -> int:
    """`rows`: every measured row on stdout, nothing judged."""
    print("".join(f"{kind}\t{key}\t{value}\n" for kind, key, value in measured_rows(scripts)), end="")
    return 0


def require_baseline(command: str, spec: baseline_ratchet.Spec, text: str) -> None:
    """A `check` with no baseline text is no verdict (ValueError: exit 2): only `update` starts one."""
    if command == "check" and not text.strip():
        raise ValueError(f"{spec.baseline} is missing or empty: freeze today's rows with `{spec.update_command}`")


def rows_files(rows_out: Optional[str], rows: List[gate_run.Row]) -> Dict[str, str]:
    """The files `--rows-out` asks for: its path -> the rows past a limit (none asked: none)."""
    return {rows_out: rows_text(rows)} if rows_out else {}


def judge_scripts(checkout: Checkout, scripts: Dict[str, str], command: str, ranges: List[str], rows_out: Optional[str]) -> int:
    """`check` or `update` over the scripts' measure."""
    spec = spec_for(checkout.registry)
    require_baseline(command, spec, checkout.files.read_text_or(spec.baseline, ""))
    rows = past_limits(measured_rows(scripts), limits_of(checkout.registry))
    for path, text in rows_files(rows_out, rows).items():
        checkout.files.write_text(path, text)
    return gate_run.judge(spec, rows, {SCANNED: len(scripts)}, command, ranges, checkout)


def ratchet_of_gate(git: tool_git.Git, checkout: Checkout, command: str, ranges: List[str], rows_out: Optional[str] = None) -> int:
    scripts = shell_scripts(git, checkout)
    if not scripts:
        raise ValueError(f"no tracked shell script under {checkout.registry.setting('shell-roots')}: the scan finds none")
    return say_rows(scripts) if command == "rows" else judge_scripts(checkout, scripts, command, ranges, rows_out)


def run(git: tool_git.Git, checkout: Checkout, args: argparse.Namespace) -> int:
    return ratchet_of_gate(git, checkout, args.command, args.range, args.rows_out)


def main(argv: List[str]) -> int:
    runner: Callable[[tool_git.Git, Checkout, argparse.Namespace], int] = run
    return gate_run.run_in("shell gate", gate_run.arguments(__doc__, argv, ("check", "update", "rows"), False, rows_out=True), runner)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
