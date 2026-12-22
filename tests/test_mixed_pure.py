"""The pure decisions split out of mixed functions (ac-mixed-1, 2026-12-22): each now runs on plain values, no fake."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class AlertPureTest(unittest.TestCase):
    def test_folded_counts_the_older_into_the_newest(self):
        es = [{"id": "b", "at": 2, "count": 2}, {"id": "a", "at": 1, "count": 3, "first_at": 0.5}]
        live, older = A.alert_folded(es)
        self.assertEqual((live["id"], [e["id"] for e in older]), ("b", ["a"]))
        self.assertEqual((live["count"], live["first_at"], live["folded"]), (5, 0.5, ["a"]))

    def test_folded_single_entry_is_left_alone(self):
        live, older = A.alert_folded([{"id": "a", "at": 1}])
        self.assertEqual((live, older), ({"id": "a", "at": 1}, []))

    def test_merged_surfaces_the_owners_when_audience_changes_and_reshows_authors(self):
        live = {"id": "x", "audience": "fixer", "surfaced": 1}
        self.assertTrue(A.alert_merged(live, {"id": "r", "audience": "owner", "verdict": "v"}))
        self.assertEqual((live["audience"], live["surfaced"], live["count"]), ("owner", 2, 2))
        author = {"id": "x", "audience": "author"}
        self.assertTrue(A.alert_merged(author, {"id": "r", "audience": "author"}))
        self.assertNotIn("surfaced", author)  # an author's reshow is no owner surfacing
        same = {"id": "x", "audience": "owner", "tier": 1}
        self.assertFalse(A.alert_merged(same, {"id": "r", "audience": "owner", "tier": 1}))


class ConflictPureTest(unittest.TestCase):
    DIFF3 = "a\n<<<<<<< ours\nO\n||||||| base\nB\n=======\nT\n>>>>>>> theirs\nz\n"

    def test_first_hunk_reads_the_diff3_text(self):
        self.assertEqual(A.diff3_first_hunk(1, self.DIFF3), (2, "O", "T"))
        self.assertIsNone(A.diff3_first_hunk(0, "clean\n"))
        self.assertIsNone(A.diff3_first_hunk(1, "no markers\n"))

    def test_resolved_takes_additions_and_refuses_errors(self):
        text = "a\n<<<<<<< ours\nb\nO\n||||||| base\nb\n=======\nb\nT\n>>>>>>> theirs\nz\n"
        got = A.diff3_resolved(1, text, "ours\n")
        self.assertEqual(got[0], "a\nb\nO\nT\nz\n")
        self.assertIsNone(A.diff3_resolved(255, text, "ours\n"))
        self.assertIsNone(A.diff3_resolved(1, self.DIFF3, "ours\n"))  # both changed the base line

    def test_prose_and_source_leave_the_generated_out(self):
        self.assertEqual(A.prose_and_source(["a.md", "b.scala", "gen.tsv", "docs/x"], ["gen.tsv"]),
                         (["a.md", "docs/x"], ["b.scala"]))


class GeneratedPureTest(unittest.TestCase):
    RULES = [{"subject": "Carry", "paths": ["t/*.tsv"]}]

    def test_rule_of_commit_needs_subject_and_every_file_in_paths(self):
        self.assertIs(A.rule_of_commit(self.RULES, "Carry the stamps", ["t/a.tsv"]), self.RULES[0])
        self.assertIsNone(A.rule_of_commit(self.RULES, "Carry x", ["t/a.tsv", "src/b.scala"]))
        self.assertIsNone(A.rule_of_commit(self.RULES, "Carry x", []))
        self.assertIsNone(A.rule_of_commit(self.RULES, "Other", ["t/a.tsv"]))

    def test_stale_changes_keeps_the_files_a_glob_names(self):
        out = "M\tsrc/A.scala\nA\tdocs/x.md\nbroken\nD\tsrc/B.scala\n"
        self.assertEqual(A.stale_changes(out, ["src/*"]), [("M", "src/A.scala"), ("D", "src/B.scala")])

    def test_registered_entry_is_first_glob_match(self):
        reg = [{"paths": ["a/*"]}, {"paths": ["*.tsv"]}]
        self.assertIs(A.registered_entry(reg, "x.tsv"), reg[1])
        self.assertIsNone(A.registered_entry(reg, "x.md"))
        self.assertIsNone(A.registered_entry([], "x.tsv"))


if __name__ == "__main__":
    unittest.main()
