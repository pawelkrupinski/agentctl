"""verdict.py: a fixer's verdict line read once (the owner, 2026-11-30: one verdict parser). What each READER takes
from it is pinned by test_verdict_characterisation.py; this is the parsed value itself."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class FixerVerdictTest(unittest.TestCase):
    def test_the_kind_after_any_markdown_and_none_for_other_words(self):
        self.assertEqual(A.verdict_kind("**LANDED 8d06b1a5ab**"), "LANDED")
        self.assertEqual(A.verdict_kind("- WAITS ON 9668b0e569 (red x): y"), "WAITS ON")
        self.assertEqual(A.verdict_kind("NOT LANDED: x"), "NOT LANDED")
        self.assertEqual(A.verdict_kind("NOT STARTED: NOT STARTED: x"), "NOT STARTED")
        for no in ("landed 8d06b1a5ab", "STALLED: no DIAGNOSED line", "RED OWNER turn 3: DIAGNOSED: quoted", "",
                   None, "GAVE UPPER: x", "BLOCKED: x"):
            self.assertIsNone(A.verdict_kind(no), no)

    def test_a_landed_names_its_sha_and_its_line_drops_the_note(self):
        v = A.parse_verdict("LANDED 8d06b1a5ab (Fixes-Red: 784badc4406e)")
        self.assertEqual((v.sha, v.line), ("8d06b1a5ab", "LANDED 8d06b1a5ab"))
        for no_sha in ("LANDED 8d06b1a5abz", "LANDED abc12", "LANDED: 8d06b1a5ab"):
            self.assertEqual((A.parse_verdict(no_sha).sha, A.parse_verdict(no_sha).line), (None, None), no_sha)

    def test_the_red_a_verdict_waits_on(self):
        w = A.parse_verdict("WAITS ON 9668b0e569 (red 9314dbe26b0a.2): its second spell").waits_on
        self.assertEqual((w.sha, w.red), ("9668b0e569", "9314dbe26b0a.2"))
        self.assertIsNone(A.parse_verdict("WAITS ON 7380cf9d7 (red of Main #2808): x").waits_on)
        self.assertIsNone(A.parse_verdict("WAITS ON e64b0746cc: no red named").waits_on)
        w = A.parse_verdict("NOT LANDED: waits on 715ab5a1a (Main's red 9314dbe26b0a) still unlanded").waits_on
        self.assertEqual((w.sha, w.red), ("715ab5a1a", "9314dbe26b0a"))
        self.assertIsNone(A.parse_verdict("DIAGNOSED: 715ab5a1a (red 9314dbe26b0a) is the cause").waits_on)

    def test_the_decide_clause_its_category_and_the_cause_before_it(self):
        v = A.parse_verdict("DIAGNOSED: two causes; Decide[irreversible]: drop the run")
        self.assertEqual((v.decide.category, v.decide.words, v.decide.asked), ("[irreversible]", "drop the run",
                                                                               "[irreversible]drop the run"))
        self.assertEqual(v.text[v.decide.at:v.decide.words_at], "Decide[irreversible]: ")
        self.assertEqual(v.cause, "two causes")
        self.assertIsNone(A.parse_verdict("DIAGNOSED: the owner must decide: x").decide)  # a DIAGNOSED's needs a `;`
        g = A.parse_verdict("GAVE UP: a design call. decide: pick one")  # a GAVE UP's stands anywhere
        self.assertEqual((g.decide.asked, g.cause), ("pick one", "a design call."))
        self.assertEqual(A.without_decide("x; decide[vault]: unlock"), "x")

    def test_the_words_after_the_kind(self):
        self.assertEqual(A.parse_verdict("**DIAGNOSED:** the cause").body, "the cause")
        self.assertEqual(A.parse_verdict("GAVE UP: cannot reproduce").cause, "cannot reproduce")
        self.assertEqual(A.parse_verdict("NOT STARTED: NOT STARTED: exit 1").body, "exit 1")

    def test_what_a_gave_up_says_of_its_red(self):
        self.assertTrue(A.parse_verdict("GAVE UP: Already Fixed upstream").claims_fixed)
        self.assertTrue(A.parse_verdict("GAVE UP: it needs the owner to choose").asks_owner)
        self.assertTrue(A.parse_verdict("GAVE UP: x; decide[vault]: unlock").asks_owner)
        self.assertFalse(A.parse_verdict("DIAGNOSED: already fixed; needs the owner").claims_fixed)
        self.assertTrue(A.parse_verdict("WAITS ON 9668b0e569: x").about_one_red)
        self.assertFalse(A.parse_verdict("GAVE UP: x").about_one_red)

    def test_the_readers_shortcuts(self):
        self.assertEqual(A.landed_sha("LANDED 8d06b1a5ab note"), "8d06b1a5ab")
        self.assertIsNone(A.landed_sha("WAITS ON 8d06b1a5ab (red x)"))
        self.assertEqual(A.not_started_words("NOT STARTED: NOT STARTED: `claude --bg` exit 1"), "`claude --bg` exit 1")
        self.assertIsNone(A.not_started_words("ended with no LANDED / GAVE UP line"))

    def test_the_last_verdict_line_of_a_text(self):
        self.assertEqual(A.last_verdict_line("I tried.\nDIAGNOSED: first\n**GAVE UP: second**\nthanks"),
                         "GAVE UP: second**")
        self.assertEqual(A.last_verdict_line("work\nLANDED 1234567abc more\nRED OWNER x: DIAGNOSED: quoted"),
                         "LANDED 1234567abc")
        self.assertIsNone(A.last_verdict_line("ended with no LANDED / GAVE UP line"))


if __name__ == "__main__":
    unittest.main()
