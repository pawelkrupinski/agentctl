"""The scratch repository quality/ratchet.py selftest judges: a clean one (the baselines are written from it) and the same one
with a violation of every measure seeded (every gate must then refuse it). A tracked-files measure reads `git ls-files`, so the
scratch tree is a real repository with its files added."""
import os
import shutil
import subprocess
import tempfile

import ratchets_library

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join("lib", "agentctl")
# The kinds the real gates must say in the scratch tree's refusal (unplaced, layer, dircycle, distance, databag and
# datafanout need a table of their own: a unit test of the library's holds them).
WANTED = ("cognitive", "cyclomatic", "inner-defs", "method-lines", "file-lines", "copies", "cycle", "suffix", "abbreviation",
          "effect", "state", "import-io", "mixed", "optional-boolean", "thread-local", "fanout", "pyright-other",
          "INBOX LOCATOR REFUSED", "NAMING REFUSED", "CONCEPT DUPLICATION")
REGISTRY = """setting\tdesign-rules\tquality/design-rules.tsv
setting\tdesign-exemptions\tquality/design-exemptions.tsv
setting\tquality-exceptions\tquality/quality-exceptions.tsv
setting\tdesign-baseline\tquality/py-design-baseline.tsv
setting\tquality-baseline\tquality/py-quality-baseline.tsv
setting\tbaselines-dir\tquality
setting\tconcept-baseline\tquality/concept-baseline.tsv
setting\tpython-roots\tlib/agentctl
setting\tpython-library\tlib
setting\tpython-test-markers\t_test.py /tests/
setting\tpyright-baseline\tquality/types-baseline.tsv
setting\tpyright-config\tquality/pyrightconfig.json
setting\tpyright-roots\tlib/agentctl
setting\tpyright-key\tmodule
setting\tpyright-debt-kind\tpyright-errors
setting\tpyright-trailer\tTyping
table\tquality/design-exemptions.tsv\ttrailers=Naming:suffix,abbreviation|Design:effect,state,import-io,mixed,optional-boolean,thread-local|Coupling:fanout,distance,layer,unplaced,dircycle,databag,datafanout;limited=yes
table\tquality/quality-exceptions.tsv\ttrailers=Complexity:cognitive,cyclomatic,inner-defs|Length:method-lines,file-lines|Duplication:copies|Coupling:cycle;limited=yes
"""
SEEDED = '''
def seeded_long_and_complex(a, b, c):
    """seeded: every complexity and length measure past its limit"""
    def one():
        def two():
            def three():
                return 1
            return three
        return two
    total = 0
''' + "".join(f'''    if a > {i} and b < {i} or c == {i}:
        for x in range({i}):
            if x % 2 and (a or b):
                total += x
''' for i in range(14)) + '''    return total + undefined_name_seeded(total)
'''
CLONE = "".join(f"    v{i} = alpha({i}, beta, gamma) + delta[{i}]\n" for i in range(12))
SEEDED_DESIGN = {
    "thing_manager": "class ThingManager:\n    pass\n",  # suffix
    "cfg_reader": "def cfg_value():\n    return 1\n",  # abbreviation
    "sweep_prune": "def sweep():\n    return 1\n",  # a clash with
    "prune_sweep": "def prune():\n    return 1\n",  # ... this one
    "direct_clock": "import time\n\n\ndef now():\n    return time.time()\n",  # effect
    "stateful": "CACHE = {}\n\n\ndef remember(key):\n    CACHE[key] = 1\n",  # state
    "loads_io": "import os\n\nHERE = os.listdir('.')\n",  # import-io
    "runs_each": "import subprocess\n\n\ndef run_each(items):\n    for item in items:\n        if item:\n            subprocess.run([item])\n",  # mixed
    "hidden_argument": "import threading\n\nSLOT = threading.local()\n",  # thread-local
    "three_state": "def decide(flag: bool | None = None):\n    return flag\n",  # optional-boolean
    "inbox_cell": "from agentctl.inboxentry import inbox_write\n\n\ndef tell():\n    return inbox_write\n",  # inbox-locator
}


def write(root, relative, text):
    path = os.path.join(root, relative)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)


def write_clean(tmp):
    """The registry, the rules, the empty exception tables, a pyright config and one tidy module."""
    write(tmp, "ratchets.tsv", REGISTRY)
    os.makedirs(os.path.join(tmp, "quality"))
    for relative in ("quality/design-rules.tsv", "quality/pyrightconfig.json"):
        shutil.copyfile(os.path.join(ROOT, relative), os.path.join(tmp, relative))
    for table in ("quality/design-exemptions.tsv", "quality/quality-exceptions.tsv"):
        write(tmp, table, "")
    write(tmp, os.path.join(LIB, "__init__.py"), "")
    write(tmp, os.path.join(LIB, "tidy.py"), "def tidy():\n    return 1\n")


def write_seeded(tmp):
    """Every kind's violation: past every complexity and length limit, a clone, a cycle, a fan-out of eleven collaborators
    (each reads the clock), and one module per design rule."""
    names = [f"p{i}" for i in range(11)]
    lib = os.path.join(tmp, LIB)
    with open(os.path.join(lib, "seed.py"), "w") as handle:
        handle.write("".join(f"from agentctl.{n} import {n}_name\n" for n in names) + "\n\n" + SEEDED
                     + "\n\ndef cloned_a(beta, gamma, delta):\n" + CLONE + "\n\ndef cloned_b(beta, gamma, delta):\n" + CLONE
                     + "\n\ndef uses_many():\n" + "\n".join(f"    {n}_name()" for n in names) + "\n" + "\n" * 480)
    for n in names:
        with open(os.path.join(lib, f"{n}.py"), "w") as handle:
            handle.write(f"import time\nfrom agentctl.seed import uses_many\n\n\ndef {n}_name():\n    time.sleep(0)\n    return uses_many()\n")
    for name, source in SEEDED_DESIGN.items():
        with open(os.path.join(lib, f"{name}.py"), "w") as handle:
            handle.write(source)


def init_repository(tmp):
    git(tmp, "init", "-q")
    add_all(tmp)


def add_all(tmp):
    git(tmp, "add", "-A")


def git(tmp, *args):
    subprocess.run(["git", "-C", tmp, *args], check=True, capture_output=True, env=ratchets_library.environment())


def missing_kinds(said):
    """The wanted kinds the refusal's text does not name."""
    return [kind for kind in WANTED if kind not in said]


def verdict(written, code, said):
    """(whether the gates held up, the line to print): the clean tree's baselines were written (`written` 0), and the
    seeded tree was refused (exit 1) naming every wanted kind."""
    missing = missing_kinds(said)
    if written:
        return False, "selftest: FAILED -- the baselines of the clean scratch tree could not be written"
    if code != 1 or missing:
        return False, f"selftest: FAILED -- exit {code}, check passed or missed a seeded violation: {', '.join(missing) or 'none missed'}\n{said[-1500:]}"
    return True, f"selftest: OK (every kind refused: {', '.join(WANTED)})"


def selftest(update, check):
    """Seeds every kind's violation into a scratch repository: `update(root)` writes the clean tree's baselines, then
    `check(root)` -> (exit code, what it said) must refuse the seeded tree, saying every wanted kind."""
    with tempfile.TemporaryDirectory() as tmp:
        write_clean(tmp)
        init_repository(tmp)
        written = update(tmp)
        write_seeded(tmp)
        add_all(tmp)
        code, said = check(tmp)
    ok, line = verdict(written, code, said)
    print(line)
    return 0 if ok else 1
