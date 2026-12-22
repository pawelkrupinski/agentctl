"""TWO FIXERS, ONE RED (2026-12-04, Stage NixOS closures #188-#190: a flaky promtool alert test).

The outside-gate owner held the red's lease and landed 5cb784ad30 (`Fixes-Red: 190`, a `group_eval_order` key) at 03:58Z.
Another lane, started on the status line's "outside-gate leased", queued ad407ccfd8 (`Fixes-Red: 47260084265`, the same
key) at 04:15Z. Both landed; the file held the key twice, promtool refused it and one more run went red. Nothing told
either session about the other. A submission naming a red whose fix another change already carries (queued or landed,
not refuted) is refused with "already fixed by"; one naming a red another session holds tells both sessions."""
import os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402

HOLDER_WT = "/Users/x/projects/movies-wt-owner-outside-gate"
LANE_WT = "/Users/x/projects/movies-stage-red"


class FixClashTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.saved = os.environ.get("AGENTCTL_INBOX_DIR")
        os.environ["AGENTCTL_INBOX_DIR"] = os.path.join(self.root, "inbox")
        self.st = A.Store(path=os.path.join(self.root, "store.db"), clock=A.epoch_now)

    def tearDown(self):
        if self.saved is None:
            os.environ.pop("AGENTCTL_INBOX_DIR", None)
        else:
            os.environ["AGENTCTL_INBOX_DIR"] = self.saved

    def red(self, state, fix=None, key="k190"):
        """The red as the store holds it: Stage NixOS closures #190, its job's id among its names."""
        data = {"key": key, "workflow": "Stage NixOS closures", "runs": ["188", "190"],
                "last_run": {"number": 190, "databaseId": 47260084265}, **({"fix": fix} if fix else {})}
        return self.st.put_item("red", key, state, data)

    def hold(self, key="k190"):
        self.st.acquire(f"red/{key}", "host:fixer:1", 900, 10800, meta={
            "kind": "owned", "worktree": HOLDER_WT, "session": "01e86063", "who": "outside-gate"})

    def fixing_change(self, state, worktree=HOLDER_WT, sha="5cb784ad309f"):
        self.st.put_item("change", "c-holder", state, {"worktree": worktree, "landed_sha": sha, "tip": sha})
        return {"entry": "c-holder", "sha": sha, "status": state}

    def submit(self, fixes, worktree=LANE_WT, commits=("d88505c02b",)):
        body = {"id": "c-lane", "worktree": worktree, "session": "075079c9", "head": "e" * 40, "commits": list(commits),
                "fixes": list(fixes)}
        return A.fix_clash(self.st, body)

    def inbox_owners(self):
        A.project_events(self.st)
        return sorted((e["owner"], e["cwd"], e["verdict"]) for e in A.inbox_entries())

    def test_a_second_fix_of_a_red_whose_fix_landed_is_refused_naming_it(self):
        self.red("fix-pending", self.fixing_change("landed"))
        with self.assertRaises(ValueError) as c:
            self.submit({"47260084265"})  # the job's id, not the run number the first fix named
        msg = str(c.exception)
        self.assertIn("already fixed by 5cb784ad30", msg)
        self.assertIn("c-holder", msg)

    def test_a_second_fix_of_a_red_whose_fix_is_queued_is_refused_too(self):
        self.red("fix-pending", self.fixing_change("queued", sha=None))
        with self.assertRaises(ValueError) as c:
            self.submit({"190"})
        self.assertIn("already fixed by c-holder", str(c.exception))

    def test_a_refuted_or_ended_fix_leaves_the_red_open_to_another(self):
        self.red("fix-pending", self.fixing_change("cancelled"))
        self.submit({"190"})  # the first fix's change ended without landing: no fix stands

    def test_a_resubmission_from_the_fixs_own_worktree_is_no_clash(self):
        self.red("fix-pending", self.fixing_change("queued", worktree=LANE_WT))
        self.submit({"190"})

    def test_a_change_naming_another_red_is_no_clash(self):
        self.red("fix-pending", self.fixing_change("landed"))
        self.submit({"77"})

    def test_a_held_red_tells_both_sessions_and_the_second_fix_goes_on(self):
        self.red("leased")
        self.hold()
        self.submit({"190"})
        got = self.inbox_owners()
        self.assertEqual([(o, cwd) for o, cwd, _v in got], [("01e86063", HOLDER_WT), ("075079c9", LANE_WT)])
        (_, _, to_holder), (_, _, to_lander) = got
        for verdict in (to_holder, to_lander):
            self.assertIn("RED LEASE CLASH", verdict)
        self.assertIn("held by outside-gate (session 01e86063, " + HOLDER_WT, to_lander)
        self.assertIn(LANE_WT, to_holder)
        self.submit({"190"})  # the same notice twice says nothing twice
        self.assertEqual(len(self.inbox_owners()), 2)

    def test_the_holder_resubmitting_its_own_fix_is_told_nothing(self):
        self.red("leased")
        self.hold()
        self.submit({"190"}, worktree=HOLDER_WT)
        self.assertEqual(self.inbox_owners(), [])

    def test_leased_view_names_the_holders_worktree_and_session(self):
        it = self.red("leased")
        self.hold()
        text, short = A.red_view(self.st, self.st.item("red", it["id"]))
        self.assertIn("movies-wt-owner-outside-gate", short)
        self.assertIn("01e86063", text)


if __name__ == "__main__":
    unittest.main()
