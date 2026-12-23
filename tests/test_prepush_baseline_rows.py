"""A RATCHET BASELINE'S ROWS ONLY FALL (2026-12-23): the exemption push 9af28b0c moved 4 `copies` rows out of
quality/py-quality-baseline.tsv, which put the file back byte-for-byte to its content before 814b1c00 (an unrelated
64-file commit that had written those rows), and prepush-check refused it as "undoes 814b1c00". Taking rows out of a
baseline the registry (`ratchets.tsv`) names is the ratchet working, not a revert; everything else stays refused."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import Base, sh  # noqa: E402

REGISTRY = "setting\tquality-baseline\tquality/py-quality-baseline.tsv\n"
BASELINE = "limit\tcopies\t0\ncopies\ta.py|b.py\t4\n"
WITH_NEW_ROWS = BASELINE + "copies\tc.py|d.py\t2\ncopies\te.py|f.py\t3\n"
CODE_OLD = "def clock_read():\n    return system_time()\n"
CODE_NEW = "def clock_read(clock):\n    return clock.now_seconds()\n"


class BaselineRowsTest(Base):
    def main_with_clock_commit(self):
        """main: the registry, the baseline and a module; then an unrelated commit that edits the module and writes two rows."""
        self.r.write("ratchets.tsv", REGISTRY)
        self.r.write("quality/py-quality-baseline.tsv", BASELINE)
        self.r.write("lib/clock.py", CODE_OLD)
        self.r.commit("registry, baseline and clock")
        self.r.write("lib/clock.py", CODE_NEW)
        self.r.write("quality/py-quality-baseline.tsv", WITH_NEW_ROWS)
        clock = self.r.commit("clock injected everywhere")
        self.r.push()
        return clock, self.r.worktree("wt-exempt", branch="exempt")

    def check(self, wt):
        return self.run_tool("prepush-check", "--max-foreign", "0", cwd=wt)

    def test_removing_rows_the_earlier_commit_wrote_is_not_an_undo(self):
        _, wt = self.main_with_clock_commit()
        self.r.write("quality/py-quality-baseline.tsv", BASELINE, at=wt)
        self.r.write("quality/quality-exceptions.tsv", "copies\tc.py|d.py\treason\ncopies\te.py|f.py\treason\n", at=wt)
        self.r.commit("Exempt 2 copies rows", at=wt)
        rc, out = self.check(wt)
        self.assertEqual(rc, 0, out)

    def test_reverting_the_earlier_commit_s_code_lines_is_still_refused(self):
        clock, wt = self.main_with_clock_commit()
        self.r.write("lib/clock.py", CODE_OLD, at=wt)
        self.r.commit("back to the system clock", at=wt)
        rc, out = self.check(wt)
        self.assertEqual(rc, 1, out)
        self.assertIn(f"lib/clock.py (undoes {clock[:10]})", out)

    def test_adding_the_rows_back_is_still_refused(self):
        _, wt = self.main_with_clock_commit()
        self.r.write("quality/py-quality-baseline.tsv", BASELINE)
        removal = self.r.commit("Exempt 2 copies rows")
        self.r.push()
        sh(wt, "git", "fetch", "-q", "origin")
        sh(wt, "git", "reset", "-q", "--hard", "origin/main")
        self.r.write("quality/py-quality-baseline.tsv", WITH_NEW_ROWS, at=wt)
        self.r.commit("the rows come back", at=wt)
        rc, out = self.check(wt)
        self.assertEqual(rc, 1, out)
        self.assertIn(f"quality/py-quality-baseline.tsv (undoes {removal[:10]})", out)

    def test_a_table_the_registry_does_not_name_gets_no_such_pass(self):
        _, wt = self.main_with_clock_commit()
        self.r.write("ratchets.tsv", "", at=wt)
        self.r.write("quality/py-quality-baseline.tsv", BASELINE, at=wt)
        self.r.commit("rows out, registry emptied", at=wt)
        rc, out = self.check(wt)
        self.assertEqual(rc, 1, out)


if __name__ == "__main__":
    unittest.main()
