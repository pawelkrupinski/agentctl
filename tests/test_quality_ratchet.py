"""The ratchets' own pieces (quality/, CLAUDE.md "The ratchets") that are agentctl's and not the shared library's: the strict-pyright
measure and the types gate over it, the pinned pyright's install, and the limits the library's quality gate holds agentctl to.
The wiring of the library's gates is tests/test_design_rules.py's; the engine (frozen rows only fall, the fall lock, the trailer
rule) is the library's, with its own tests. Tool-free: pyright's report is fed as a value; the hook's `ratchet.py selftest` runs
the real tools."""
import os, subprocess, sys, tempfile, unittest, unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401  (the harness: HOME, PATH, git config)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "quality"))
import ratchets_library, tools, typecheck, types_gate  # noqa: E402

ratchets_library.enable()
from ratchets import baseline_ratchet, config, design_check, py_quality, rules_table  # noqa: E402
from ratchets.seams.tool_files import Files  # noqa: E402


def diagnostic(path, line, severity="error", rule="reportArgumentType"):
    return {"file": path, "severity": severity, "message": "one\nmore", "rule": rule,
            "range": {"start": {"line": line - 1, "character": 0}, "end": {"line": line - 1, "character": 1}}}


class TypecheckTest(unittest.TestCase):
    def test_only_errors_of_lib_agentctl_count_each_under_its_module_and_line(self):
        root = tempfile.mkdtemp()
        lib = os.path.join(root, "lib", "agentctl")
        os.makedirs(lib)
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


class TypesGateTest(unittest.TestCase):
    """THE SPLIT (the owner, 2026-12-07): `pyright-errors` is annotation debt (recordable under `Typing:`); `pyright-other`
    is every other rule, limit 0 and no row, whatever the baseline or a trailer says."""

    def test_the_measured_rows_are_both_limits_and_a_row_per_module_with_debt(self):
        errors = [("a", 2, "m", "reportMissingParameterType"), ("a", 3, "m", "reportUnknownVariableType"), ("b", 1, "m", "reportArgumentType")]
        self.assertEqual([("limit", "pyright-errors", 0), ("limit", "pyright-other", 0), ("pyright-errors", "a", 2),
                          ("pyright-other", "b", 1)], types_gate.measured_rows(errors))

    def test_another_rules_error_may_not_rise_in_the_baseline_but_annotation_debt_may_under_its_trailer(self):
        spec, old = types_gate.SPEC, {("limit", "pyright-errors"): 0, ("limit", "pyright-other"): 0}
        debt, other = {**old, ("pyright-errors", "a"): 3}, {**old, ("pyright-other", "a"): 1}
        refused = baseline_ratchet.growth(spec, spec.unadmitted, old, other, spec.follows())
        self.assertEqual(1, len(refused), refused)
        self.assertIn("pyright-other a", refused[0])
        self.assertEqual([], baseline_ratchet.growth(spec, spec.unadmitted, old, debt, spec.follows()))
        self.assertEqual({"Typing": ("pyright-errors",)}, spec.admitted)

    def test_a_row_past_its_limit_with_no_baseline_row_is_a_violation_of_either_kind(self):
        spec = types_gate.SPEC
        baseline = {("limit", "pyright-errors"): 0, ("limit", "pyright-other"): 0}
        current = {**baseline, ("pyright-errors", "a"): 3, ("pyright-other", "b"): 1}
        found = baseline_ratchet.violations(spec, current, baseline, spec.follows())
        self.assertTrue(any("pyright-errors a" in v for v in found) and any("pyright-other b" in v for v in found), found)

    def test_the_baseline_is_the_one_the_hook_holds_and_update_rewrites(self):
        self.assertEqual("quality/types-baseline.tsv", types_gate.SPEC.baseline)
        self.assertEqual("python3 quality/ratchet.py update", types_gate.SPEC.update_command)


class LimitsMatchMoviesTest(unittest.TestCase):
    def test_the_library_gate_holds_agentctl_to_the_movies_ratchets_limits(self):
        rules = rules_table.with_defaults(Files.here(), "")
        self.assertEqual({"cognitive": 10, "cyclomatic": 10, "inner-defs": 2, "method-lines": 50, "file-lines": 500,
                          "copies": 0, "cycle": 0}, py_quality.limits_of(rules))
        self.assertEqual(50, rules.limit("clone-tokens"))

    def test_agentctl_overrides_no_shared_limit(self):
        """quality/design-rules.tsv holds agentctl's own rows only: a `limit`, `suffix` or `abbreviation` row there would be a
        second copy of the library's defaults (or a loosening that needs its trailer)."""
        with open(os.path.join(os.path.dirname(HERE), "quality", "design-rules.tsv")) as f:
            kinds = {line.split("\t")[0] for line in f if line.strip() and not line.startswith("#")}
        self.assertEqual({"adapter", "distance", "layer"}, kinds)


class TrailerPolicyTest(unittest.TestCase):
    def test_every_quality_and_design_kind_is_admitted_by_its_trailer(self):
        """agentctl's policy since before the library: a rise lands with the kind's trailer (Complexity:, Length:, Duplication:,
        Naming:, Design:, Coupling:). The library refuses them by default, so ratchets.tsv says `none` for both gates."""
        registry = config.load(Files.here(), os.path.dirname(HERE), {})
        quality, design = py_quality.spec_for(registry), design_check.spec_for(registry)
        self.assertEqual(((), ()), (quality.unadmitted, design.unadmitted))
        self.assertEqual(py_quality.TRAILERS, quality.admitted)
        self.assertEqual(design_check.TRAILERS, design.admitted)


if __name__ == "__main__":
    unittest.main()
