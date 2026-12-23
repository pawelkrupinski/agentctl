"""THE DESIGN REFUSALS FAIL CLOSED, proved by mutation (the movies repository's design_check_mutation_test.py model): each
mutant is the checkout's own gate code -- quality/design.py (the inbox locator and name clash refusals), quality/ratchet.py
(which gates run) -- with ONE rule taken out, and tests/test_design_rules.py must FAIL
against every one: a rule whose removal no test notices could silently stop holding. (The rules the library measures are its
own, mutation-tested there.) A mutant is applied by exact text; one whose text is not in its file exactly once fails this test
too (the code changed: re-aim the mutant)."""
import os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401  (the harness: HOME, PATH, git config)

ROOT = os.path.dirname(HERE)
TEST = os.path.join(HERE, "test_design_rules.py")
# name -> (file, exact text in it, what replaces it)
MUTANTS = {
    "permutations allowed": ("quality/design.py", "if (package, frozenset(names)) not in ALLOWED_PERMUTATIONS:", "if False:"),
    "a clash does not refuse": ("quality/design.py", "for clash in permutations_of(modules_of(texts, registry))]", "for clash in []]"),
    "the inbox locator's names pass": ("quality/design.py", "held.update(n for n in names if n in INBOX_LOCATOR_NAMES or n in cells.get(module, ()))", "pass"),
    "an inbox cell passes": ("quality/design.py", "        held = set(module_inbox_cells(tree))\n", "        held = set()\n"),
    "an inbox locator does not refuse": ("quality/design.py", "if len(locators) > INBOX_LOCATOR_CEILING:", "if False:"),
    "no types gate": ("quality/ratchet.py", '("types", [*python, "-m", "ratchets.py_types", command, *scope]),\n', ""),
    "no concepts gate": ("quality/ratchet.py", ',\n           ("concepts", [*python, "-m", "ratchets.concept_gate", command, *scope])]', "]"),
    "no tables gate": ("quality/ratchet.py", 'out = [("tables", [*python, "-m", "ratchets.tables", "check", *scope]),\n           ("quality"', 'out = [("quality"'),
    "no agentctl design gate": ("quality/ratchet.py", "    if command == \"check\":\n        out.append", "    if False:\n        out.append"),
    "no trailer lint": ("quality/ratchet.py", 'if command == "check" and ranges:', "if False:"),
    "the library is not on the path": ("quality/ratchets_library.py", 'env["PYTHONPATH"] = os.pathsep.join(p for p in (package_directory(root), env.get("PYTHONPATH", "")) if p)', "pass"),
    "a verdict of 2 reads as refused": ("quality/ratchet.py", '{0: "OK", 1: "REFUSED"}.get(code, "COULD NOT MEASURE")', '{0: "OK"}.get(code, "REFUSED")'),
    "no adapter row for the quality tools": ("quality/design-rules.tsv", "adapter\tpy\tquality/ratchet.py\tprocess\n", ""),
}


def scratch(root):
    for name in ("quality", "devtools", "vendor"):
        shutil.copytree(os.path.join(ROOT, name), os.path.join(root, name), ignore=shutil.ignore_patterns("__pycache__"))


def mutate(root, path, old, new):
    full = os.path.join(root, path)
    with open(full) as f:
        text = f.read()
    if text.count(old) != 1:
        raise AssertionError(f"mutant text not in {path} exactly once: {old!r}")
    with open(full, "w") as f:
        f.write(text.replace(old, new))


def run_test(root):
    env = {**os.environ, "DESIGN_RULES_UNDER_TEST": root}
    done = subprocess.run([sys.executable, TEST], env=env, capture_output=True, text=True, timeout=600)
    return done.returncode, done.stdout + done.stderr


class DesignRulesMutationTest(unittest.TestCase):
    def test_the_rules_test_passes_against_the_unmutated_copy(self):
        with tempfile.TemporaryDirectory() as root:
            scratch(root)
            rc, out = run_test(root)
        self.assertEqual(0, rc, out[-1500:])


def mutant_test(name, path, old, new):
    """One test per mutant: the rules test, run against the copy with this one mutation, must fail. (One test running
    every mutant in turn took ~45 s of the harness's 60 s per-test bound and timed out under load.)"""
    def test(self):
        with tempfile.TemporaryDirectory() as root:
            scratch(root)
            mutate(root, path, old, new)
            rc, out = run_test(root)
        self.assertNotEqual(0, rc, f"tests/test_design_rules.py does not catch the mutant {name!r}")
    return test


for number, (mutant, (mutant_path, mutant_old, mutant_new)) in enumerate(MUTANTS.items()):
    setattr(DesignRulesMutationTest, f"test_the_rules_test_fails_against_mutant_{number:02d}",
            mutant_test(mutant, mutant_path, mutant_old, mutant_new))


if __name__ == "__main__":
    unittest.main()
