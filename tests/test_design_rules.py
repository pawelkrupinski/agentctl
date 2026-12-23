"""agentctl's design rules, as agentctl states them: the rules table the shared library's design_check reads
(quality/design-rules.tsv: the adapters, the distance directory, the layers), the refusals no baseline admits (quality/design.py:
a process-wide inbox writer, a blocked name clash) and the wiring that holds them (quality/ratchet.py). The rules themselves
-- naming, collaborators, the data guard, packages, the design lint -- are the library's, with its own tests
(vendor/ratchets, pawelkrupinski/ratchets python/tests).
DESIGN_RULES_UNDER_TEST names another copy of the checkout (tests/test_design_rules_mutation.py's)."""
import ast, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401  (the harness: HOME, PATH, git config)

ROOT = os.environ.get("DESIGN_RULES_UNDER_TEST") or os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "quality"))
import design  # noqa: E402
import ratchet  # noqa: E402
import ratchets_library  # noqa: E402
import seed_tree  # noqa: E402

ratchets_library.enable(ROOT)
from ratchets import config, design_measure, py_measure, rules_table  # noqa: E402
from ratchets.seams.tool_files import Files  # noqa: E402

REGISTRY = config.Config(settings={**config.SETTINGS, "python-library": "lib"})
PURE = "import dataclasses\n@dataclasses.dataclass(frozen=True)\nclass Point:\n    x: int\n\ndef twice(n):\n    return 2 * n\n"
CLOCK = "import time\n\ndef now():\n    return time.time()\n"
EACH = "import subprocess\n\ndef run_each(items):\n    for item in items:\n        if item:\n            subprocess.run([item])\n"


def real_rules():
    """The library's defaults under the checkout's own table: what the real gate measures with."""
    with open(os.path.join(ROOT, "quality", "design-rules.tsv")) as f:
        return rules_table.with_defaults(Files.here(), f.read())


def read_tree(lib):
    """{lib/agentctl/<name>: source} of every module file in the scratch tree's package directory."""
    out = {}
    for name in sorted(os.listdir(lib)):
        if name.endswith(".py"):
            with open(os.path.join(lib, name)) as f:
                out[f"{seed_tree.LIB}/{name}"] = f.read()
    return out


def design_rows(files):
    """{(kind, key): value} of the sources `files` under the real rules, read as the real gate reads them."""
    trees, unparsed = py_measure.parse_all(files)
    assert not unparsed, unparsed
    modules = design_measure.modules_of(trees, set(), REGISTRY.setting("python-library"))
    return {(kind, key): value for kind, key, value in design_measure.rows(modules, real_rules())}


class InboxWriterTest(unittest.TestCase):
    """THE INBOX WRITER IS A PARAMETER (2026-11-30): importing the removed locator's names, or a module-level InboxWriter
    cell (or a `wire_*inbox*` filling one) another module imports, BLOCKS -- ceiling 0, no trailer."""

    def test_a_writer_taking_the_inbox_as_a_parameter_is_no_locator(self):
        taker = "def tell(inbox):\n    return inbox.write('land', 'x', [], [], 0)\n"
        self.assertEqual([], design.inbox_locators_of({"lib/agentctl/ok.py": taker}))

    def test_importing_the_removed_locators_names_is_one(self):
        old = "from agentctl.inboxentry import inbox_write\n\ndef tell():\n    return inbox_write\n"
        self.assertEqual(["lib/agentctl/old.py: inbox_write"], design.inbox_locators_of({"lib/agentctl/old.py": old}))

    def test_a_module_level_inbox_writer_cell_and_its_readers_and_a_wiring_function_are_all_locators(self):
        files = {"lib/agentctl/cell.py": "from agentctl.inboxentry import InboxWriter\n\nPROCESS = InboxWriter(None, None)\n",
                 "lib/agentctl/reader.py": "from agentctl.cell import PROCESS\n\ndef tell():\n    return PROCESS\n",
                 "lib/agentctl/wiring.py": "def wire_the_inbox(w):\n    return w\n"}
        self.assertEqual(["lib/agentctl/cell.py: PROCESS", "lib/agentctl/reader.py: PROCESS",
                          "lib/agentctl/wiring.py: wire_the_inbox"], design.inbox_locators_of(files))

    def test_a_locator_is_refused_whatever_a_baseline_says(self):
        files = {"lib/agentctl/old.py": "from agentctl.inboxentry import inbox_write\n\ndef tell():\n    return inbox_write\n"}
        refused = design.refusals(files, REGISTRY)
        self.assertEqual(1, len(refused))
        self.assertTrue(refused[0].startswith("INBOX LOCATOR REFUSED"), refused)


class NameClashTest(unittest.TestCase):
    def test_two_names_of_one_package_in_another_word_order_are_refused(self):
        refused = design.refusals({"lib/agentctl/prune_sweep.py": PURE, "lib/agentctl/sweep_prune.py": PURE}, REGISTRY)
        self.assertEqual(1, len(refused))
        self.assertTrue(refused[0].startswith("NAMING REFUSED"), refused)
        self.assertIn("prune_sweep", refused[0])

    def test_unrelated_names_are_not_a_clash(self):
        self.assertEqual([], design.refusals({"lib/agentctl/prune.py": PURE, "lib/agentctl/sweep.py": PURE}, REGISTRY))


class RealRulesTableTest(unittest.TestCase):
    def test_a_direct_clock_is_an_effect_outside_an_adapter_row_and_none_inside_it(self):
        rows = design_rows({"lib/agentctl/leaky.py": CLOCK, "lib/agentctl/clock.py": CLOCK})
        self.assertIn(("effect", "lib/agentctl/leaky.py"), rows)
        self.assertNotIn(("effect", "lib/agentctl/clock.py"), rows)

    def test_the_quality_tools_entry_points_are_adapters_for_what_they_run(self):
        rows = design_rows({"quality/ratchet.py": "import subprocess\n\ndef run(argv):\n    return subprocess.run(argv)\n"})
        self.assertNotIn(("effect", "quality/ratchet.py"), rows)

    def test_a_function_doing_io_and_deciding_is_a_mixed_row_with_the_cyclomatic_as_its_value(self):
        rows = design_rows({"lib/agentctl/each.py": EACH})
        self.assertEqual(3, rows[("mixed", "lib/agentctl/each.py:run_each")])

    def test_an_optional_boolean_is_a_row(self):
        rows = design_rows({"lib/agentctl/three.py": "def decide(flag: bool | None = None):\n    return flag\n"})
        self.assertEqual(1, rows[("optional-boolean", "lib/agentctl/three.py")])


    def test_the_limits_are_the_library_defaults(self):
        rules = real_rules()
        self.assertEqual((9, 0.2, 10), (rules.limit("fanout"), rules.limit("distance"), rules.limit("cognitive")))


class SeededTreeTest(unittest.TestCase):
    """The selftest's scratch tree has every design kind the real gates must refuse, a blocked clash and an inbox locator."""

    def test_the_seeded_tree_has_every_design_kind_a_blocked_clash_and_a_locator(self):
        with tempfile.TemporaryDirectory() as tmp:
            seed_tree.write_clean(tmp)
            seed_tree.write_seeded(tmp)
            files = read_tree(os.path.join(tmp, seed_tree.LIB))
        kinds = {kind for kind, _ in design_rows(files)}
        self.assertGreaterEqual(kinds, {"suffix", "abbreviation", "effect", "state", "import-io", "mixed", "thread-local",
                                        "optional-boolean", "fanout"})
        self.assertEqual(2, len(design.refusals(files, REGISTRY)))


class WiringTest(unittest.TestCase):
    """quality/ratchet.py runs every gate: the library's tables, quality and design, agentctl's types and own design, and the
    trailer lint over a range."""

    def names(self, command, ranges=()):
        return [name for name, _ in ratchet.gates(command, list(ranges), ROOT)]

    def test_check_runs_every_gate_and_the_trailer_lint_only_over_a_range(self):
        self.assertEqual(["tables", "quality", "design", "types", "concepts", "agentctl design"], self.names("check"))
        self.assertEqual(["tables", "quality", "design", "types", "concepts", "agentctl design", "trailers"], self.names("check", ["a..b"]))

    def test_a_hooks_repository_variables_never_reach_a_gate_or_the_scratch_repository(self):
        """2026-12-20: the pre-push hook runs the selftest with GIT_DIR naming the PUSHING repository: the scratch `git add -A`
        staged the scratch tree into the pushing checkout's index and every gate read that index, so the seeded files were
        not there to refuse (selftest FAILED, the checkout showed every file deleted)."""
        env = ratchets_library.environment(ROOT, {"GIT_DIR": "/x/.git", "GIT_WORK_TREE": "/x", "HOME": "/h"})
        self.assertEqual("/h", env["HOME"])
        self.assertEqual([], [k for k in env if k.startswith("GIT_")])
        with tempfile.TemporaryDirectory() as other, tempfile.TemporaryDirectory() as scratch:
            subprocess.run(["git", "-C", other, "init", "-q"], check=True)
            with open(os.path.join(scratch, "a.py"), "w") as f:
                f.write("x = 1\n")
            saved = os.environ.get("GIT_DIR")
            os.environ["GIT_DIR"] = os.path.join(other, ".git")
            try:
                seed_tree.init_repository(scratch)
            finally:
                os.environ.pop("GIT_DIR") if saved is None else os.environ.__setitem__("GIT_DIR", saved)
            staged = subprocess.run(["git", "-C", other, "ls-files"], capture_output=True, text=True, check=True).stdout
            self.assertEqual("", staged, "the other repository's index is untouched")
            self.assertTrue(os.path.isdir(os.path.join(scratch, ".git")))

    def test_update_writes_the_baselines_and_runs_no_refusal_only_gate(self):
        self.assertEqual(["tables", "quality", "design", "types", "concepts"], self.names("update"))

    def test_the_library_gates_run_from_the_vendored_package(self):
        env = ratchets_library.environment(ROOT, {})
        self.assertEqual(os.path.join(ROOT, "vendor", "ratchets", "python"), env["PYTHONPATH"])

    def test_the_worst_exit_wins(self):
        self.assertEqual("OK", ratchet.verdict_of(0))
        self.assertEqual("REFUSED", ratchet.verdict_of(1))
        self.assertEqual("COULD NOT MEASURE", ratchet.verdict_of(2))


class LibraryGateTest(unittest.TestCase):
    """The real wiring on a scratch repository: a frozen row holds, a new violation is refused, a recorded one holds."""

    def gate(self, root, command):
        env = ratchets_library.environment(ROOT)
        argv = [sys.executable, "-B", "-m", "ratchets.design_check", command]
        return subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True).returncode

    def seed(self, root, files):
        for path, source in files.items():
            os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
            with open(os.path.join(root, path), "w") as f:
                f.write(source)
        seed_tree.add_all(root)

    def test_a_new_violation_is_refused_and_a_frozen_one_is_not(self):
        with tempfile.TemporaryDirectory() as root:
            seed_tree.write_clean(root)
            seed_tree.init_repository(root)
            self.seed(root, {"lib/agentctl/clock.py": CLOCK})
            self.assertEqual(0, self.gate(root, "update"))
            self.assertEqual(0, self.gate(root, "check"))
            self.seed(root, {"lib/agentctl/leaky.py": CLOCK})
            self.assertEqual(1, self.gate(root, "check"))


if __name__ == "__main__":
    unittest.main()
