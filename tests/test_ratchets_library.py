"""THE SHARED RATCHETS LIBRARY IS CONSUMED AS DESIGNED (vendor/ratchets, devtools/ratchetslib.py, quality/ratchets_library.py): vendored
at a release tag, byte-equal to what its table records, and none of what it replaced is back. agentctl vendors it rather than
pinning a submodule because ci-runner runs agentctl from `git archive` of its mirror, which carries no submodule's files
(devtools/ratchetslib.py says so)."""
import hashlib, os, re, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401  (the harness: HOME, PATH, git config)

ROOT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(ROOT, "devtools"), os.path.join(ROOT, "quality")]
import ratchets_library  # noqa: E402
import ratchetslib  # noqa: E402

# What the library holds now: a copy of any of these back in agentctl is a second implementation that drifts.
RETIRED = ("devtools/design_rules", "devtools/lib", "quality/measure.py", "quality/quality-baseline.tsv", "quality/design-baseline.tsv")
LIBRARY_MODULES = ("baseline_ratchet", "trailers", "exemptions", "rules_table", "design_lint", "python_facts", "collaborators",
                   "packages", "naming", "thread_locals", "optional_booleans", "splits", "imports", "model", "coupling_reasons",
                   "tool_git", "tool_process", "ps_table", "atomic")


class VendoredLibraryTest(unittest.TestCase):
    def test_every_file_has_its_recorded_digest_and_nothing_else_is_there(self):
        self.assertEqual([], ratchetslib.problems(ROOT))

    def test_the_pin_is_a_release_tag_and_its_commit(self):
        meta, digests = ratchetslib.read_table(ROOT)
        self.assertRegex(meta["tag"], r"^v\d+\.\d+\.\d+$")
        self.assertRegex(meta["commit"], r"^[0-9a-f]{40}$")
        self.assertIn("python/ratchets/baseline_ratchet.py", digests)
        self.assertIn("defaults/design-rules.defaults.tsv", digests)
        self.assertIn("node/pyright/package-lock.json", digests)  # the pinned pyright the types gate installs

    def test_an_edited_an_added_and_a_missing_file_are_each_a_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(os.path.join(ROOT, "vendor"), os.path.join(tmp, "vendor"), ignore=shutil.ignore_patterns("__pycache__"))
            with open(os.path.join(tmp, "vendor", "ratchets", "LICENSE"), "a") as f:
                f.write("edited\n")
            with open(os.path.join(tmp, "vendor", "ratchets", "python", "ratchets", "extra.py"), "w") as f:
                f.write("x = 1\n")
            os.remove(os.path.join(tmp, "vendor", "ratchets", "defaults", "design-rules.defaults.tsv"))
            found = "\n".join(ratchetslib.problems(tmp))
        self.assertIn("LICENSE: edited here", found)
        self.assertIn("extra.py: not in", found)
        self.assertIn("design-rules.defaults.tsv: missing", found)

    def test_a_table_that_cannot_be_read_is_could_not_check_not_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                ratchetslib.problems(tmp)

    def test_sync_vendors_a_tag_of_a_library_checkout_and_check_then_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            library, root = os.path.join(tmp, "library"), os.path.join(tmp, "consumer")
            os.makedirs(os.path.join(library, "python", "ratchets"))
            os.makedirs(os.path.join(library, "defaults"))
            os.makedirs(os.path.join(library, "node", "pyright"))
            for rel, text in (("python/ratchets/__init__.py", ""), ("python/ratchets/a.py", "a = 1\n"), ("defaults/d.tsv", "limit\n"),
                              ("node/pyright/package.json", "{}\n"), ("LICENSE", "MIT\n")):
                with open(os.path.join(library, rel), "w") as f:
                    f.write(text)
            git = lambda *a: subprocess.run(["git", "-C", library, *a], capture_output=True, text=True, check=True).stdout.strip()
            git("init", "-q", "-b", "main")
            git("add", "-A")
            git("commit", "-qm", "release")
            git("tag", "v1.2.3")
            os.makedirs(root)
            self.assertEqual(5, ratchetslib.sync(root, library, "v1.2.3"))
            self.assertEqual([], ratchetslib.problems(root))
            meta, _ = ratchetslib.read_table(root)
            self.assertEqual((git("rev-parse", "v1.2.3"), "v1.2.3"), (meta["commit"], meta["tag"]))
            self.assertEqual(([], []), ratchetslib.library_problems(root, library))
            git("tag", "v1.3.0")
            self.assertEqual(1, len(ratchetslib.library_problems(root, library)[1]), "a newer release is said, not a problem")
            with self.assertRaises(ValueError):
                ratchetslib.sync(root, library, "main")  # a branch is no release


class NothingItReplacedIsBackTest(unittest.TestCase):
    """A guard against return: the engine and measure copies the library now holds, and the retired baselines and sync of
    movies' rows, are gone and stay gone."""

    def tracked(self):
        out = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True, check=True).stdout.split()
        return [p for p in out if os.path.exists(os.path.join(ROOT, p))]

    def test_no_retired_file_is_tracked(self):
        back = [p for p in self.tracked() if any(p == r or p.startswith(r + "/") for r in RETIRED)]
        self.assertEqual([], back, "the library holds these now: fix it there, then `devtools/ratchetslib.py sync <tag>`")

    def test_no_module_of_the_library_is_copied_into_the_tool_directories(self):
        """(lib/agentctl/trailers.py is agentctl's own, the landing trailers: only the tool directories held copies.)"""
        copies = [p for p in self.tracked() if p.startswith(("devtools/", "quality/")) and p.endswith(".py")
                  and os.path.basename(p)[:-3] in LIBRARY_MODULES]
        self.assertEqual([], copies, "a second implementation of a library module drifts; import it from ratchets")

    def test_the_vendored_movies_table_holds_only_the_pinned_pyright(self):
        with open(os.path.join(ROOT, "quality", "pyright", "VENDORED.tsv")) as f:
            copies = [line.split("\t")[0] for line in f if line.strip() and not line.startswith("#")]
        self.assertEqual(["quality/pyright/package.json", "quality/pyright/package-lock.json"], copies)

    def test_the_registry_names_no_python_file_outside_what_the_gates_hold(self):
        with open(os.path.join(ROOT, "ratchets.tsv")) as f:
            rows = [line.rstrip("\n").split("\t") for line in f if line.strip() and not line.startswith("#")]
        roots = next(r[2] for r in rows if r[:2] == ["setting", "python-roots"]).split()
        self.assertNotIn("vendor", roots, "the vendored library is not held to agentctl's ratchets")
        self.assertEqual({"lib/agentctl", "quality", "devtools"}, set(roots))


class EnableTest(unittest.TestCase):
    def test_enable_without_the_package_is_exit_2_saying_how_to_restore_it(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit) as raised:
            ratchets_library.enable(tmp)
        self.assertEqual(2, raised.exception.code)

    def test_the_environment_puts_the_package_first_and_keeps_the_rest(self):
        env = ratchets_library.environment("/r", {"PYTHONPATH": "/x", "HOME": "/h"})
        self.assertEqual(f"/r/vendor/ratchets/python{os.pathsep}/x", env["PYTHONPATH"])
        self.assertEqual("/h", env["HOME"])


if __name__ == "__main__":
    unittest.main()
