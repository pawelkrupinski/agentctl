"""`agentctl config`'s decisions as plain functions over values (no fakes), and its file leaf (knobsource) against a temp dir."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402

KNOB = {"name": "AGENTCTL_A_KNOB", "key": "a_knob", "default": 5, "doc": "how many | of a"}


class ConfigDecisionsTest(unittest.TestCase):
    def test_knobs_in_lists_what_the_texts_read_by_name_and_leaves_the_internal_ones(self):
        texts = [("a.py", 'A = 7  # the a\nx = env_number("AGENTCTL_ZED", A)\ny = os.environ.get("AGENTCTL_STORE_TOKEN")\n'),
                 ("b.py", 'z = env_text("AGENTCTL_ALPHA", "hi")  # an alpha\n')]
        knobs = A.knobs_in(texts)
        self.assertEqual([k["name"] for k in knobs], ["AGENTCTL_ALPHA", "AGENTCTL_ZED"])
        self.assertEqual((knobs[0]["default"], knobs[0]["doc"], knobs[0]["where"]), ("hi", "an alpha", "b.py"))
        self.assertEqual((knobs[1]["default"], knobs[1]["doc"]), (7, "the a"))

    def test_the_defaults_file_comments_every_knob_out_at_its_default(self):
        text = A.defaults_text_of([KNOB, {**KNOB, "key": "b", "default": None, "doc": ""}])
        self.assertIn("# how many | of a\n# a_knob = 5\n# b = \"\"\n", text)

    def test_the_doc_table_escapes_a_bar_and_marks_a_missing_default(self):
        doc = A.doc_text_of([KNOB, {**KNOB, "key": "b", "name": "AGENTCTL_B", "default": None, "doc": ""}])
        self.assertIn("| `a_knob` | `AGENTCTL_A_KNOB` | `5` | how many / of a |", doc)
        self.assertIn("| `b` | `AGENTCTL_B` | - | - |", doc)
        self.assertTrue(doc.startswith(A.CONFIG_DOC_BEGIN) and doc.endswith(A.CONFIG_DOC_END))

    def test_the_generated_section_is_replaced_and_a_file_without_one_is_refused(self):
        text = f"head\n{A.CONFIG_DOC_BEGIN}\nold\n{A.CONFIG_DOC_END}\ntail\n"
        self.assertEqual(A.doc_replaced(text, "NEW", "f.md"), "head\nNEW\ntail\n")
        with self.assertRaises(SystemExit) as raised:
            A.doc_replaced("nothing\n", "NEW", "f.md")
        self.assertIn("f.md has no generated config section", str(raised.exception))

    def test_the_files_line_marks_a_missing_file_and_says_none_for_no_file(self):
        self.assertEqual(A.files_line_of([("/a", True), ("/b", False)]), "files: /a, /b (none)")
        self.assertEqual(A.files_line_of([]), "files: none")

    def test_a_knob_line_shows_a_set_knob_and_every_knob_only_with_every(self):
        source = {"AGENTCTL_A_KNOB": "/f.toml"}
        self.assertEqual(A.knob_line_of(KNOB, False, source, "9"), f"  {'a_knob':<28} = 9  (/f.toml)")
        self.assertEqual(A.knob_line_of(KNOB, False, {}, "9"), f"  {'a_knob':<28} = 9  (environment)")
        self.assertIsNone(A.knob_line_of(KNOB, False, {}, None))
        self.assertEqual(A.knob_line_of(KNOB, True, {}, None), f"  {'a_knob':<28} = 5  (default)")
        self.assertEqual(A.knob_line_of(KNOB, False, {}, ""), f"  {'a_knob':<28} =   (environment)", "set to '' is set")

    def test_the_show_lines_put_the_unreadable_files_before_the_knobs(self):
        other = {**KNOB, "key": "b", "name": "AGENTCTL_B"}
        lines = A.show_lines_of(["f: bad"], [KNOB, other], False, {}, {"AGENTCTL_B": "1"})
        self.assertEqual(lines, ["  UNREADABLE f: bad", f"  {'b':<28} = 1  (environment)"])


class KnobSourceTest(unittest.TestCase):
    def test_the_leaf_reads_writes_and_finds_a_file(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "x.md")
        self.assertFalse(A.path_exists(path))
        A.replace_file_text(path, "text")
        self.assertTrue(A.path_exists(path))
        self.assertEqual(A.file_text(path), "text")

    def test_the_code_texts_are_the_entry_and_every_part(self):
        names = [rel for rel, _text in A.config_source_text()]
        self.assertEqual(names[0], "agentctl")
        self.assertIn("lib/agentctl/config.py", names)


if __name__ == "__main__":
    unittest.main()
