"""The ratchets' own pieces (quality/, CLAUDE.md "The ratchets") that are agentctl's and not the shared library's: the strict-pyright
config and the registry rows that wire the library's types gate, and the limits the library's quality gate holds agentctl to.
The wiring of the library's gates is tests/test_design_rules.py's; the engine (frozen rows only fall, the fall lock, the trailer
rule) is the library's, with its own tests. Tool-free: pyright's report is fed as a value; the hook's `ratchet.py selftest` runs
the real tools."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401  (the harness: HOME, PATH, git config)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "quality"))
import ratchets_library  # noqa: E402

ratchets_library.enable()
from ratchets import baseline_ratchet, config, design_check, py_quality, py_types, rules_table  # noqa: E402
from ratchets.seams.tool_files import Files  # noqa: E402


class PyrightConfigTest(unittest.TestCase):
    def test_the_config_is_movies_rule_set(self):
        """ONE TYPE CHECKER (movies docs/type-checker-choice.md): strict, movies' warn-list; the pinned pyright is the library's."""
        import json
        root = os.path.dirname(HERE)
        config = json.load(open(os.path.join(root, "quality", "pyrightconfig.json")))
        self.assertEqual(json.load(open(os.path.join(root, "pyrightconfig.json"))), {"extends": "quality/pyrightconfig.json"})
        self.assertEqual(config["typeCheckingMode"], "strict")
        self.assertEqual({k for k, v in config.items() if v == "warning"},
                         {"reportUnknownVariableType", "reportUnknownArgumentType", "reportUnknownMemberType",
                          "reportUnknownLambdaType", "reportMissingImports"})


class TypesGateWiringTest(unittest.TestCase):
    """THE SPLIT (the owner, 2026-12-07): `pyright-errors` is annotation debt (recordable under `Typing:`); `pyright-other` is every
    other rule, limit 0 and no row, whatever the baseline or a trailer says. The gate is the library's py_types (its own tests hold the
    verdicts); here: the registry wires it as agentctl always held it."""

    def spec(self):
        return py_types.spec_for(config.load(Files.here(), os.path.dirname(HERE), {}))

    def test_the_registry_names_the_baseline_the_kinds_and_the_trailer(self):
        spec = self.spec()
        self.assertEqual("quality/types-baseline.tsv", spec.baseline)
        self.assertEqual({"Typing": ("pyright-errors",)}, spec.admitted)
        self.assertEqual(("pyright-other",), spec.unadmitted)

    def test_another_rules_error_may_not_rise_in_the_baseline_but_annotation_debt_may_under_its_trailer(self):
        spec, old = self.spec(), {("limit", "pyright-errors"): 0, ("limit", "pyright-other"): 0}
        debt, other = {**old, ("pyright-errors", "a"): 3}, {**old, ("pyright-other", "a"): 1}
        refused = baseline_ratchet.growth(spec, spec.unadmitted, old, other, spec.follows())
        self.assertEqual(1, len(refused), refused)
        self.assertIn("pyright-other a", refused[0])
        self.assertEqual([], baseline_ratchet.growth(spec, spec.unadmitted, old, debt, spec.follows()))

    def test_a_module_not_a_file_is_the_key_and_the_scope_is_lib_agentctl(self):
        registry = config.load(Files.here(), os.path.dirname(HERE), {})
        self.assertEqual(("module", "lib/agentctl"), (registry.setting("pyright-key"), registry.setting("pyright-roots")))
        self.assertEqual("quality/pyrightconfig.json", registry.setting("pyright-config"))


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
