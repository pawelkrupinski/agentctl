"""The ratchets (quality/ratchet.py, CLAUDE.md "The ratchets"): a seeded violation of each refuses, a frozen row may
only fall, and a baseline grows only in a commit carrying its trailer. Tool-free: the tool-measured kinds (cognitive,
cyclomatic, pyright-errors) are fed as rows here; the hook's `ratchet.py selftest` seeds them through the real tools."""
import contextlib, io, os, subprocess, sys, tempfile, textwrap, unittest, unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401  (the harness: HOME, PATH, git config)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "quality"))
import measure, ratchet, tools, typecheck  # noqa: E402
import baseline_ratchet  # noqa: E402  (ratchet put devtools/design_rules on the path)

WHICH = ("quality", "types")  # the design ratchet has its own tests (tests/test_design_rules.py)


def tree(parts):
    root = tempfile.mkdtemp()
    lib = os.path.join(root, "lib", "agentctl")
    os.makedirs(lib)
    os.makedirs(os.path.join(root, "quality"))
    with open(os.path.join(lib, "__init__.py"), "w") as f:
        f.write(f"MODULES = {tuple(parts)!r}\n")
    for name, text in parts.items():
        with open(os.path.join(lib, f"{name}.py"), "w") as f:
            f.write(textwrap.dedent(text))
    with ratchet.in_checkout(root), contextlib.redirect_stdout(io.StringIO()):  # baselines holding the limits alone: every row is new
        for name in WHICH:
            rows = ratchet.current_rows(root, which=(name,), analysers={}, type_rows=[])[name]
            baseline_ratchet.update(ratchet.SPECS[name], {k: v for k, v in rows.items() if k[0] == "limit"})
    return root


def quiet_check(root, ranges=(), type_rows=()):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        rc = ratchet.check(root, ranges, which=WHICH, analysers={}, type_rows=list(type_rows))
    return rc, out.getvalue()


LONG = "def long_one():\n" + "".join(f"    x{i} = {i}\n" for i in range(55)) + "    return x0\n"


class SeededViolationTest(unittest.TestCase):
    def test_a_new_function_past_the_length_limit_refuses(self):
        rc, out = quiet_check(tree({"a": LONG}))
        self.assertEqual(rc, 1)
        self.assertIn("method-lines long_one: 57, past the limit 50 (no baseline row)", out)

    def test_nested_defs_clones_and_cycles_refuse(self):
        nested = "def outer():\n    def a():\n        def b():\n            def c():\n                pass\n"
        clone = "".join(f"    v{i} = alpha({i}, beta) + gamma[{i}]\n" for i in range(8))
        parts = {"a": "".join(f"from agentctl.p{i} import p{i}\n" for i in range(10)) + "\n\n" + nested
                 + "\n\ndef c1():\n" + clone + "\n\ndef c2():\n" + clone
                 + "\n\ndef many():\n" + "".join(f"    p{i}()\n" for i in range(10))}
        parts.update({f"p{i}": f"from agentctl.a import many\n\n\ndef p{i}():\n    return many()\n" for i in range(10)})
        rc, out = quiet_check(tree(parts))
        self.assertEqual(rc, 1)
        for line in ("inner-defs outer: 3, past the limit 2", "copies a: 2, past the limit 0", "cycle p3: 1, past the limit 0"):
            self.assertIn(line, out)

    def test_a_type_error_row_past_its_baseline_refuses(self):
        rc, out = quiet_check(tree({"a": "x = 1\n"}), type_rows=[("pyright-errors", "a", 3)])
        self.assertEqual(rc, 1)
        self.assertIn("TYPES GREW", out)
        self.assertIn("pyright-errors a: 3, past the limit 0 (no baseline row)", out)

    def test_another_rules_error_row_is_refused_where_annotation_debt_is_not(self):
        """THE SPLIT (the owner, 2026-12-07): `pyright-errors` is annotation debt (recordable under `Typing:`);
        `pyright-other` is every other rule, limit 0 and no row, whatever the baseline or a trailer says."""
        debt = quiet_check(tree({"a": "x = 1\n"}), type_rows=[("pyright-errors", "a", 3)])
        other = quiet_check(tree({"a": "x = 1\n"}), type_rows=[("pyright-other", "a", 1)])
        self.assertEqual((debt[0], other[0]), (1, 1))
        self.assertIn("pyright-other a: 1, past the limit 0 (no baseline row)", other[1])

    def test_update_records_debt_but_never_another_rules_error(self):
        root = tree({"a": "x = 1\n"})
        baseline = os.path.join(root, "quality", "types-baseline.tsv")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ratchet.update(root, which=WHICH, analysers={}, type_rows=[("pyright-errors", "a", 2)]), 0)
            self.assertIn("pyright-errors\ta\t2\n", open(baseline).read())
            self.assertEqual(ratchet.update(root, which=WHICH, analysers={}, type_rows=[("pyright-other", "a", 1)]), 1)
        self.assertNotIn("pyright-other\ta", open(baseline).read())
        self.assertIn("limit\tpyright-other\t0\n", open(baseline).read())


class ImportGraphTest(unittest.TestCase):
    def test_parts_importing_each_other_are_in_a_cycle(self):  # the collaborator fan-out is the design ratchet's
        parts = {"a": "from agentctl.p0 import p0\n\n\ndef many():\n    return p0()\n",
                 "p0": "from agentctl.a import many\n\n\ndef p0():\n    return many()\n"}
        rc, out = quiet_check(tree(parts))
        self.assertIn("cycle a: 1, past the limit 0", out)

    def test_a_module_uses_exactly_the_modules_it_imports(self):
        """A registration into another module's table (the store's MACHINES, each machine's row registered by its
        owner) uses the table's module through its import; the table's module does not use it back."""
        graph = measure.part_graph([(p, path) for p, path in measure.sources(tree({
            "base": "TABLE = {}\n\n\ndef helper():\n    return 1\n",
            "owner": "from agentctl.base import TABLE\n\nLIMIT = 3\nTABLE['owner'] = LIMIT\n",
            "module": "import os\nfrom agentctl.base import helper as h\n\n\ndef k():\n    return h(), os.sep\n"}))
            if p != "__init__"])
        self.assertEqual(graph, {"base": set(), "owner": {"base"}, "module": {"base"}})


class FrozenRowsOnlyFallTest(unittest.TestCase):
    def test_rise_refuses_an_unrecorded_fall_refuses_and_update_records_the_fall(self):
        root = tree({"a": LONG})
        with contextlib.redirect_stdout(io.StringIO()):
            ratchet.update(root, which=WHICH, analysers={}, type_rows=[])
        self.assertEqual(quiet_check(root)[0], 0)
        path = os.path.join(root, "lib", "agentctl", "a.py")
        with open(path, "a") as f:
            f.write("".join(f"x{i} = 0\n" for i in range(3)))
        self.assertEqual(quiet_check(root)[0], 0)  # module-level lines are no function's
        with open(path, "w") as f:
            f.write(LONG.replace("    return x0\n", "    y = 1\n    return x0\n"))
        rc, out = quiet_check(root)
        self.assertEqual(rc, 1)
        self.assertIn("method-lines long_one: 58, past its baseline 57", out)
        with open(path, "w") as f:
            f.write("def long_one():\n    return 0\n")
        rc, out = quiet_check(root)  # THE FALL LOCK (movies 2a65c3fb37): an unrecorded fall is headroom to creep back
        self.assertEqual(rc, 1)
        self.assertIn("FELL BELOW quality/quality-baseline.tsv, UNRECORDED", out)
        self.assertIn("method-lines long_one 57 -> within the limit", out)
        with contextlib.redirect_stdout(io.StringIO()):
            ratchet.update(root, which=WHICH, analysers={}, type_rows=[])
        self.assertEqual(quiet_check(root)[0], 0)

    def test_a_moved_function_keeps_its_row(self):
        root = tree({"a": LONG, "b": "y = 1\n"})
        with contextlib.redirect_stdout(io.StringIO()):
            ratchet.update(root, which=WHICH, analysers={}, type_rows=[])
        lib = os.path.join(root, "lib", "agentctl")
        open(os.path.join(lib, "a.py"), "w").write("y0 = 1\n")
        open(os.path.join(lib, "b.py"), "w").write(LONG)
        self.assertEqual(quiet_check(root)[0], 0)


class TrailerAttributionTest(unittest.TestCase):
    def git(self, root, *args):
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=True).stdout.strip()

    def test_a_typing_trailer_admits_no_row_of_another_rules_errors(self):
        root = tree({"a": "x = 1\n"})
        with contextlib.redirect_stdout(io.StringIO()):
            ratchet.update(root, which=WHICH, analysers={}, type_rows=[])
        self.git(root, "init", "-q")
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", "base")
        base = self.git(root, "rev-parse", "HEAD")
        with open(os.path.join(root, "quality", "types-baseline.tsv"), "a") as f:
            f.write("pyright-other\ta\t1\n")  # written by hand: `update` would refuse it
        self.git(root, "commit", "-qam", "record it\n\nTyping: a seeded error of another rule\nCo-Authored-By: t <t@t>")
        rc, out = quiet_check(root, [f"{base}..HEAD"], type_rows=[("pyright-other", "a", 1)])
        self.assertEqual(rc, 1)
        self.assertIn("no trailer admits a rise", out)

    def test_a_grown_baseline_needs_its_kinds_trailer_in_the_commit_growing_it(self):
        root = tree({"a": "def short():\n    return 1\n"})
        with contextlib.redirect_stdout(io.StringIO()):
            ratchet.update(root, which=WHICH, analysers={}, type_rows=[])
        self.git(root, "init", "-q")
        self.git(root, "add", "-A")
        self.git(root, "commit", "-qm", "base")
        base = self.git(root, "rev-parse", "HEAD")
        open(os.path.join(root, "lib", "agentctl", "a.py"), "w").write(LONG)
        with contextlib.redirect_stdout(io.StringIO()):
            ratchet.update(root, which=WHICH, analysers={}, type_rows=[])
        self.git(root, "commit", "-qam", "grow without a trailer")
        rc, out = quiet_check(root, [f"{base}..HEAD"])
        self.assertEqual(rc, 1)
        self.assertIn("with no `Length: <why>` trailer", out)
        self.git(root, "commit", "-q", "--amend", "-m", "grow\n\nLength: a seeded long function, kept as it is")
        self.assertEqual(quiet_check(root, [f"{base}..HEAD"])[0], 0)


def diagnostic(path, line, severity="error", rule="reportArgumentType"):
    return {"file": path, "severity": severity, "message": "one\nmore", "rule": rule,
            "range": {"start": {"line": line - 1, "character": 0}, "end": {"line": line - 1, "character": 1}}}


class TypecheckTest(unittest.TestCase):
    def test_only_errors_of_lib_agentctl_count_each_under_its_module_and_line(self):
        root = tree({"a": "x = 1\n", "b": "y = 2\n"})
        lib = os.path.join(root, "lib", "agentctl")
        report = {"generalDiagnostics": [
            diagnostic(os.path.join(lib, "a.py"), 2), diagnostic(os.path.join(lib, "b.py"), 1),
            diagnostic(os.path.join(lib, "b.py"), 3, rule="reportMissingParameterType"),
            diagnostic(os.path.join(lib, "a.py"), 4, severity="warning"),  # a warning counts nowhere
            diagnostic(os.path.join(root, "quality", "x.py"), 1)]}  # outside lib/agentctl
        errors = typecheck.parse(report, root)
        self.assertEqual([(m, line) for m, line, *_ in errors], [("a", 2), ("b", 1), ("b", 3)])
        self.assertEqual(errors[0][2], "one  [reportArgumentType]")
        # reportMissingParameterType is annotation debt (its row); reportArgumentType is every other rule (pyright-other)
        self.assertEqual(typecheck.rows(errors), [("pyright-errors", "b", 1), ("pyright-other", "a", 1), ("pyright-other", "b", 1)])

    def test_pyright_runs_over_the_checkouts_own_config_and_a_crash_is_no_measure(self):
        seen = []

        def run(cmd, **kw):
            seen.append((cmd, kw["cwd"]))
            return subprocess.CompletedProcess(cmd, 1, stdout='{"generalDiagnostics": []}', stderr="")
        self.assertEqual(typecheck.report("/r", "/p/index.js", run=run), {"generalDiagnostics": []})
        self.assertEqual(seen, [(["node", "/p/index.js", "--outputjson", "--project", "/r/quality/pyrightconfig.json"], "/r")])
        crash = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 2, stdout="", stderr="boom")
        with self.assertRaises(SystemExit) as e:
            typecheck.report("/r", "/p/index.js", run=crash)
        self.assertIn("pyright failed (exit 2)", str(e.exception))

    def test_the_config_is_movies_rule_set_and_the_pin_is_movies(self):
        """ONE TYPE CHECKER (movies docs/type-checker-choice.md): strict, movies' warn-list, movies' pinned lock."""
        import json
        root = os.path.dirname(HERE)
        config = json.load(open(os.path.join(root, "quality", "pyrightconfig.json")))
        self.assertEqual(json.load(open(os.path.join(root, "pyrightconfig.json"))), {"extends": "quality/pyrightconfig.json"})
        self.assertEqual(config["typeCheckingMode"], "strict")
        self.assertEqual({k for k, v in config.items() if v == "warning"},
                         {"reportUnknownVariableType", "reportUnknownArgumentType", "reportUnknownMemberType",
                          "reportUnknownLambdaType", "reportMissingImports"})
        manifest = json.load(open(os.path.join(root, "quality", "pyright", "package.json")))
        self.assertRegex(manifest["devDependencies"]["pyright"], r"^\d+\.\d+\.\d+$")  # an exact pin


NPM = lambda name: f"/bin/{name}"  # noqa: E731  (an installed npm)


class PyrightInstallTest(unittest.TestCase):
    def manifests(self):
        d = tempfile.mkdtemp()
        for name in tools.PYRIGHT_MANIFESTS:
            with open(os.path.join(d, name), "w") as f:
                f.write(f"{name}\n")
        return d

    def test_npm_ci_installs_it_once_into_the_lock_keyed_directory(self):
        manifests, home, calls = self.manifests(), tempfile.mkdtemp(), []

        def run(cmd, cwd, **kw):
            calls.append(cmd)
            os.makedirs(os.path.join(cwd, "node_modules", "pyright"))
            open(os.path.join(cwd, "node_modules", "pyright", "index.js"), "w").close()
            return subprocess.CompletedProcess(cmd, 0, "", "")
        with unittest.mock.patch.dict(os.environ, {"AGENTCTL_QUALITY_HOME": home}):
            entry = tools.ensure_pyright(manifests, run=run, which=NPM)
            self.assertEqual(tools.ensure_pyright(manifests, run=run, which=NPM), entry)
            installed = tools.pyright_dir(manifests)
        self.assertEqual(calls, [["/bin/npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]])
        self.assertEqual(entry, os.path.join(installed, "node_modules", "pyright", "index.js"))
        self.assertEqual(os.listdir(home), [os.path.basename(installed)])  # no build directory left

    def test_a_failed_npm_ci_blocks_with_the_fix_and_leaves_nothing(self):
        manifests, home = self.manifests(), tempfile.mkdtemp()
        failed = lambda cmd, cwd, **kw: subprocess.CompletedProcess(cmd, 1, "", "ENOTFOUND registry.npmjs.org")
        with unittest.mock.patch.dict(os.environ, {"AGENTCTL_QUALITY_HOME": home}), self.assertRaises(SystemExit) as e:
            tools.ensure_pyright(manifests, run=failed, which=NPM)
        self.assertIn("npm ci of pyright failed", str(e.exception))
        self.assertIn("ENOTFOUND", str(e.exception))
        self.assertEqual(os.listdir(home), [])

    def test_no_npm_blocks_with_the_install_hint_and_leaves_nothing(self):
        manifests, home = self.manifests(), tempfile.mkdtemp()
        with unittest.mock.patch.dict(os.environ, {"AGENTCTL_QUALITY_HOME": home}), self.assertRaises(SystemExit) as e:
            tools.ensure_pyright(manifests, run=None, which=lambda name: None)
        self.assertIn("npm is not installed (pyright runs on node): brew install node", str(e.exception))
        self.assertEqual(os.listdir(home), [])


class LimitsMatchMoviesTest(unittest.TestCase):
    def test_the_limits_are_the_movies_ratchets(self):
        self.assertEqual(measure.LIMITS, {"cognitive": 10, "cyclomatic": 10, "inner-defs": 2, "method-lines": 50,
                                          "file-lines": 500, "copies": 0, "cycle": 0})
        self.assertEqual(measure.CLONE_TOKENS, 50)


if __name__ == "__main__":
    unittest.main()
