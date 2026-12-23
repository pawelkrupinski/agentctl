#!/usr/bin/env python3
"""agentctl's ratchets (CLAUDE.md, "The ratchets"): the code's measures may not grow past their checked-in baselines.

  quality/ratchet.py check [--range A..B ...]   every gate, then each range's commits that grew a baseline judged
                                                (exit 0 holds, 1 any refusal, 2 could not measure)
  quality/ratchet.py update                     rewrite every baseline from the measure (falls recorded; a rise is
                                                refused where no trailer admits it, else committed with its trailer)
  quality/ratchet.py selftest                   seeds a violation of every measure into a scratch repository and checks
                                                the real gates refuse it (the hook runs it first: a gate that measures
                                                nothing must never pass)

A WRAPPER over the shared ratchets library (vendor/ratchets, released at a tag; ratchets.tsv holds agentctl's settings):

  python3 -m ratchets.tables check          the exception tables (dated, specific whys; a row added carries its trailer)
  python3 -m ratchets.py_quality            quality/py-quality-baseline.tsv: cognitive, cyclomatic, inner-defs, method-lines,
                                            file-lines, copies, cycle -- a rise needs its trailer (Complexity:, Length:,
                                            Duplication:, Coupling:; ratchets.tsv: quality-unadmitted none) or a dated row
                                            of quality/quality-exceptions.tsv
  python3 -m ratchets.design_check          quality/py-design-baseline.tsv: suffix, abbreviation, effect, state, import-io,
                                            mixed, optional-boolean, thread-local, fanout, distance, layer, databag,
                                            datafanout, unplaced, dircycle -- a rise needs `Naming:` / `Design:` /
                                            `Coupling:` (design-unadmitted none) or a quality/design-exemptions.tsv row
  python3 -m ratchets.trailers lint         over each range: trailers placed in the final block, known keys
  python3 -m ratchets.concept_gate          quality/concept-baseline.tsv: one concept written twice with other names, a total
                                            that only falls (no trailer admits a rise)
  python3 -m ratchets.py_types              quality/types-baseline.tsv: strict pyright's annotation debt (`Typing:` for a
                                            rise; `pyright-other` has no row, ever)
and agentctl's own gate, which the library has no equivalent of:
  python3 quality/design.py check           a process-wide inbox writer and a name clash block; no trailer admits one

Each gate runs as its own process from the checkout root, so a failure of one never hides another."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import ratchets_library  # noqa: E402
import seed_tree  # noqa: E402

COULD_NOT_MEASURE = 2


def range_arguments(ranges):
    return [argument for rng in ranges for argument in ("--range", rng)]


def gates(command, ranges, root):
    """The gates `command` (check | update) runs over the checkout `root`, in order: (name, argv)."""
    python, scope = [sys.executable, "-B"], range_arguments(ranges)
    out = [("tables", [*python, "-m", "ratchets.tables", "check", *scope]),
           ("quality", [*python, "-m", "ratchets.py_quality", command, *scope]),
           ("design", [*python, "-m", "ratchets.design_check", command, *scope]),
           ("types", [*python, "-m", "ratchets.py_types", command, *scope]),
           ("concepts", [*python, "-m", "ratchets.concept_gate", command, *scope])]
    if command == "check":
        out.append(("agentctl design", [*python, os.path.join(HERE, "design.py"), "check", "--root", root, *scope]))
    if command == "check" and ranges:
        out.append(("trailers", [*python, "-m", "ratchets.trailers", "lint", *scope]))
    return out


def run_gate(root, env, name, argv):
    """One gate in the checkout `root`: its exit code (a refusal 1, could-not-measure 2)."""
    code = subprocess.run(argv, cwd=root, env=env).returncode
    print(f"ratchets: {name}: exit {code}" if code else f"ratchets: {name}: ok")
    return code


def run_gates(root, command, ranges):
    """Every gate of `command` in the checkout `root`; the worst exit code."""
    env = ratchets_library.environment(ROOT)
    return max([run_gate(root, env, name, argv) for name, argv in gates(command, ranges, root)])


def verdict_of(code):
    return {0: "OK", 1: "REFUSED"}.get(code, "COULD NOT MEASURE")


def check(root, ranges=()):
    worst = run_gates(root, "check", list(ranges))
    print(f"ratchets: {verdict_of(worst)}")
    return worst


def update(root):
    return run_gates(root, "update", [])


def check_captured(root):
    """(exit code, everything said) of `check` over `root`, for the selftest's judgement."""
    done = subprocess.run([sys.executable, "-B", __file__, "check", "--root", root], capture_output=True, text=True)
    return done.returncode, done.stdout + done.stderr


def main(argv):
    root = os.path.abspath(argv[argv.index("--root") + 1]) if "--root" in argv else ROOT
    if argv[:1] == ["check"]:
        return check(root, [argv[i + 1] for i, a in enumerate(argv) if a == "--range"])
    if argv[:1] == ["update"]:
        return update(root)
    if argv[:1] == ["selftest"]:
        return seed_tree.selftest(update, check_captured)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
