"""Every tests/test_*.py loads the hermetic harness (tests/harness.py, directly or through test_agentctl / another test
module) BEFORE it imports the `agentctl` package: a worker process shares its imports across tests, so a module that
loads the package first leaves every later test unhermetic (2026-12-14: test_orphantree made the owner wrapper's turn
never end). The check reads each module's top-level imports in order."""
import ast, os, unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def first_import_violation(source):
    """The first top-level `agentctl` import that comes before any harness-loading import, as (line, module); None if clean."""
    for node in ast.parse(source).body:
        names = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names] if isinstance(node, ast.Import) else []
        for name in names:
            if name == "harness" or name.startswith("test_") or name == "agentctl_view":
                return None  # the harness is loaded (a test module imports it first) before any agentctl import
            if name == "agentctl" or name.startswith("agentctl."):
                return node.lineno, name
    return None


class HarnessFirstTest(unittest.TestCase):
    def test_no_test_module_imports_agentctl_before_the_harness(self):
        bad = {}
        for fn in sorted(os.listdir(HERE)):
            if fn.startswith("test_") and fn.endswith(".py"):
                with open(os.path.join(HERE, fn)) as f:
                    v = first_import_violation(f.read())
                if v:
                    bad[fn] = v
        self.assertEqual(bad, {}, "import harness (or test_agentctl's A) before `agentctl`: tests/test_orphantree.py's lesson")

    def test_the_old_test_orphantree_is_caught_and_the_fixed_one_is_not(self):
        old = ("import os, sys, tempfile, unittest\n\nsys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))\n"
               "from agentctl.orphantree import candidate_tree  # noqa: E402\n")
        new = "import os, sys\nsys.path.insert(0, os.path.dirname(__file__))\nfrom test_agentctl import A\n"
        self.assertEqual(first_import_violation(old), (4, "agentctl.orphantree"))
        self.assertIsNone(first_import_violation(new))
        self.assertIsNone(first_import_violation("import harness\nfrom agentctl.x import y\n"))


if __name__ == "__main__":
    unittest.main()
