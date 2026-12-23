"""THE STEP'S OWN COMMIT IS NEVER THE CHANGE'S (2026-12-03, generated.py): the commits a repo's land-before-queue step
writes (movies' `Carry the identity stamps`) are dropped by a land's rebase and by a queue pick that they conflict in or
whose base main has moved past; a real code conflict still refuses."""
import argparse, contextlib, io, json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A, Repo, sh  # noqa: E402
from fake_clock import FakeClock  # noqa: E402

REGISTRY = os.path.join(os.path.dirname(HERE), "red-repos.json")
RULE = next(g for r in json.load(open(REGISTRY))["repos"] for g in r.get("droppable_commits", []))  # the registered one
STALE_PATHS = RULE["stale_paths"]
VERDICT = "test/resources/identity-what-if-verdicts/head-base.tsv"  # the what-if record land-before-queue commits beside the rows
IDENTITY_CODE = "identity/src/main/scala/services/identity/Resolver.scala"
TABLE = "test/resources/identity-stamp-carry.tsv"
RANGES = "test/resources/identity-stamp-carry-ranges.tsv"
SUBJECT = "Carry the identity stamps: the change"


class DroppableCommitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = os.path.realpath(self.tmp.name)
        saved = {k: os.environ.get(k) for k in ("AGENTCTL_STATE_ROOT", "AGENTCTL_RED_REPOS")}
        os.environ["AGENTCTL_STATE_ROOT"] = os.path.join(t, "state")
        self.r = Repo(t)
        repos = os.path.join(t, "red-repos.json")
        with open(repos, "w") as f:
            json.dump({"repos": [{"repo": A.slug(self.r.path), "gate": [["Main", "main.yml"]], "droppable_commits": [RULE]}]}, f)
        os.environ["AGENTCTL_RED_REPOS"] = repos
        for c in A.PROCESS_CACHES:
            c.clear()

        def restore():
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
            for c in A.PROCESS_CACHES:
                c.clear()
        self.addCleanup(restore)
        self.r.write(TABLE, "base\n")
        self.r.write("worker/src/main/Code.scala", "code\n")
        self.r.write(IDENTITY_CODE, "val a = 1\n// note\n")
        self.r.commit("the tables")
        self.r.push()
        self.fork = sh(self.r.path, "git", "rev-parse", "HEAD")

    def main_moves(self, rel, text, msg):
        """Main moves on from the fork by one commit (made in a side worktree, pushed)."""
        wt = self.r.worktree("other", base=self.fork)
        self.r.write(rel, text, at=wt)
        self.r.commit(msg, at=wt)
        self.r.push(at=wt)

    def change_with_carry(self, change_file="change.txt"):
        """The change's own commit and the step's carry commit above it, on the fork."""
        self.r.write(change_file, "the change\n")
        own = self.r.commit("the change")
        self.r.write(TABLE, "base\ncarried\n")
        self.r.write(RANGES, "range\n")
        self.r.write(VERDICT, "what-if verdict\n")
        carry = self.r.commit(SUBJECT)
        return own, carry

    def sync(self):
        sh_ = lambda *args: A.subprocess.run(args, cwd=self.r.path, capture_output=True, text=True)  # noqa: E731
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc, head = A.sync(self.r.path, "origin/main", sh_, FakeClock(), A.CurrentStore(A.process_store, A.epoch_now), None, {})
        return rc, head, out.getvalue()

    def pick(self, commits, onto):
        sh(self.r.path, "git", "checkout", "-q", "--detach", onto)
        skipped: list = []
        with contextlib.redirect_stderr(io.StringIO()):
            conflict = A.pick(self.r.path, commits, skipped=skipped)
        return conflict, skipped

    # ---- a land's rebase
    def test_a_land_whose_carry_conflicts_with_mains_own_drops_it_and_lands(self):
        self.change_with_carry()
        self.main_moves(TABLE, "base\nmains\n", "Carry the identity stamps: main's own")
        rc, head, out = self.sync()
        self.assertIsNone(rc, out)
        self.assertEqual(A.git(self.r.path, "show", f"{head}:{TABLE}"), "base\nmains\n", "main's table, not the stale carry")
        self.assertEqual(A.git(self.r.path, "show", f"{head}:change.txt"), "the change\n")
        self.assertIn("dropping the step's own commit", out)

    def test_a_land_drops_a_carry_that_would_apply_cleanly_but_is_stale(self):
        self.change_with_carry()
        self.main_moves(IDENTITY_CODE, "val a = 2\n// note\n", "identity code")
        rc, head, out = self.sync()
        self.assertIsNone(rc, out)
        self.assertEqual(A.git(self.r.path, "show", f"{head}:{TABLE}"), "base\n")

    def test_a_real_code_conflict_still_refuses_the_land(self):
        self.r.write("worker/src/main/Code.scala", "mine\n")
        self.r.commit("the change")
        self.main_moves("worker/src/main/Code.scala", "theirs\n", "main's edit")
        rc, _head, out = self.sync()
        self.assertEqual(rc, 1)
        self.assertIn("conflicts in: worker/src/main/Code.scala", out)

    def test_a_land_drops_a_carry_that_also_writes_the_what_if_record(self):
        self.change_with_carry()
        self.main_moves(IDENTITY_CODE, "val a = 2\n// note\n", "identity code")
        rc, head, out = self.sync()
        self.assertIsNone(rc, out)
        self.assertIn("dropping the step's own commit", out)
        self.assertEqual(A.git(self.r.path, "show", f"{head}:{TABLE}"), "base\n")

    # ---- after the landing
    def test_a_carry_the_pick_dropped_is_no_commit_land_until_done_still_owes(self):
        """The change reached main without its carry (main moved: the stamps bump); the carry left on the branch is moot,
        so --until-done cleans up instead of answering `NOT DONE: 1 local commit` on every call (movies fanout-1, 2026-12-11)."""
        wt = self.r.worktree("lane", branch="lane")
        self.r.write("change.txt", "the change\n", at=wt)
        own = self.r.commit("the change", at=wt)
        self.r.write(TABLE, "base\ncarried\n", at=wt)
        self.r.write(RANGES, "range\n", at=wt)
        self.r.write(VERDICT, "what-if verdict\n", at=wt)
        carry = self.r.commit(SUBJECT, at=wt)
        self.r.push(at=wt, ref=f"{own}:main")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = A.until_done_finish(wt, "e1", own, argparse.Namespace(), now=A.epoch_now())
        self.assertEqual(rc, 0, out.getvalue())
        self.assertFalse(os.path.isdir(wt), "the worktree is removed")
        self.assertTrue(carry)

    def test_a_commit_of_the_changes_own_left_behind_still_keeps_the_worktree(self):
        wt = self.r.worktree("lane", branch="lane")
        self.r.write("change.txt", "the change\n", at=wt)
        own = self.r.commit("the change", at=wt)
        self.r.write("more.txt", "more\n", at=wt)
        self.r.commit("more of the change", at=wt)
        self.r.push(at=wt, ref=f"{own}:main")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = A.until_done_finish(wt, "e1", own, argparse.Namespace(), now=A.epoch_now())
        self.assertEqual(rc, 3, out.getvalue())
        self.assertTrue(os.path.isdir(wt))

    # ---- the queue's pick
    def test_a_pick_drops_a_conflicting_carry_commit_and_keeps_the_change(self):
        own, carry = self.change_with_carry()
        self.main_moves(TABLE, "base\nmains\n", "Carry the identity stamps: main's own")
        conflict, skipped = self.pick([own, carry], "origin/main")
        self.assertIsNone(conflict)
        self.assertEqual([c for c, _w in skipped], [carry])
        self.assertEqual(A.git(self.r.path, "show", f"HEAD:{TABLE}"), "base\nmains\n")
        self.assertTrue(os.path.exists(os.path.join(self.r.path, "change.txt")))

    def test_a_pick_turns_a_stale_row_into_a_bump_not_a_rejection(self):
        own, carry = self.change_with_carry()
        self.main_moves(IDENTITY_CODE, "val a = 2\n// note\n", "identity code")
        conflict, skipped = self.pick([own, carry], "origin/main")
        self.assertIsNone(conflict)
        self.assertEqual([c for c, _w in skipped], [carry])
        self.assertEqual(A.git(self.r.path, "show", f"HEAD:{TABLE}"), "base\n", "no carry row: the stamps bump")

    def test_a_pick_keeps_a_carry_whose_base_main_did_not_move_past(self):
        own, carry = self.change_with_carry()
        self.main_moves("docs/notes.md", "notes\n", "docs only")
        conflict, skipped = self.pick([own, carry], "origin/main")
        self.assertEqual((conflict, skipped), (None, []))
        self.assertEqual(A.git(self.r.path, "show", f"HEAD:{TABLE}"), "base\ncarried\n")

    def test_a_pick_still_reports_a_real_conflict(self):
        self.r.write("worker/src/main/Code.scala", "mine\n")
        own = self.r.commit("the change")
        self.main_moves("worker/src/main/Code.scala", "theirs\n", "main's edit")
        conflict, _skipped = self.pick([own], "origin/main")
        self.assertEqual(conflict, ["worker/src/main/Code.scala"])

    # ---- a batch's assembly and a check's rebase (2026-12-03: quiet-tick, filing-alloc, snapshot-4b6 rejected `stampcarry`)
    def test_a_pick_drops_a_carry_written_with_its_what_if_record_over_identity_code(self):
        own, carry = self.change_with_carry()
        self.main_moves(IDENTITY_CODE, "val a = 2\n// note\n", "identity code landed meanwhile")
        conflict, skipped = self.pick([own, carry], "origin/main")
        self.assertIsNone(conflict)
        self.assertEqual([c for c, _w in skipped], [carry], "a stale carry is dropped, never rejected")
        self.assertFalse(os.path.exists(os.path.join(self.r.path, VERDICT)))
        self.assertEqual(A.git(self.r.path, "show", f"HEAD:{TABLE}"), "base\n")

    def test_a_pick_drops_a_carry_after_an_earlier_batch_members_identity_code(self):
        own, carry = self.change_with_carry()
        wt = self.r.worktree("member1", base=self.fork)
        self.r.write(IDENTITY_CODE, "val a = 3\n// note\n", at=wt)
        member1 = self.r.commit("an earlier member's identity code", at=wt)
        sh(self.r.path, "git", "checkout", "-q", "--detach", "origin/main")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(A.pick(self.r.path, [member1]))
        skipped: list = []
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(A.pick(self.r.path, [own, carry], skipped=skipped))
        self.assertEqual([c for c, _w in skipped], [carry])

    def test_a_pick_keeps_the_carry_of_a_change_that_itself_changes_digested_code(self):
        self.r.write(IDENTITY_CODE, "val a = 9\n// note\n")
        own = self.r.commit("the change's own identity code")
        self.r.write(TABLE, "base\ncarried\n")
        carry = self.r.commit(SUBJECT)
        self.main_moves("docs/notes.md", "notes\n", "docs only")
        conflict, skipped = self.pick([own, carry], "origin/main")
        self.assertEqual((conflict, skipped), (None, []), "the change's own code is no move of main")
        self.assertEqual(A.git(self.r.path, "show", f"HEAD:{TABLE}"), "base\ncarried\n")

    def test_a_real_conflict_in_the_changes_own_commit_still_refuses_beside_a_carry(self):
        self.r.write("worker/src/main/Code.scala", "mine\n")
        own = self.r.commit("the change")
        self.r.write(TABLE, "base\ncarried\n")
        self.r.write(VERDICT, "what-if verdict\n")
        carry = self.r.commit(SUBJECT)
        wt = self.r.worktree("other", base=self.fork)
        self.r.write("worker/src/main/Code.scala", "theirs\n", at=wt)
        self.r.write(IDENTITY_CODE, "val a = 2\n// note\n", at=wt)
        self.r.commit("main's edit and identity code", at=wt)
        self.r.push(at=wt)
        conflict, _skipped = self.pick([own, carry], "origin/main")
        self.assertEqual(conflict, ["worker/src/main/Code.scala"])

    # ---- what makes a carry stale: only an input the identity stamps digest (build.sbt's stamp task, IdentityRulesSources)
    def kept_after_main_moves(self, rel, text):
        own, carry = self.change_with_carry()
        self.main_moves(rel, text, "main moves")
        conflict, skipped = self.pick([own, carry], "origin/main")
        self.assertIsNone(conflict)
        return skipped

    def test_main_changing_code_no_stamp_reads_leaves_the_carry(self):
        for rel in ("worker/src/main/Code.scala", "web/src/main/Page.scala", "scrapers/src/main/Cinema.scala",
                    "conf/application.conf", "test/resources/title-rules.tsv", "project/Coupling.scala"):
            with self.subTest(rel=rel):
                self.setUp()
                self.assertEqual(self.kept_after_main_moves(rel, "other\n"), [], rel)
                self.assertEqual(A.git(self.r.path, "show", f"HEAD:{TABLE}"), "base\ncarried\n")

    def test_main_changing_a_comment_of_digested_code_leaves_the_carry(self):
        self.assertEqual(self.kept_after_main_moves(IDENTITY_CODE, "val a = 1\n// a new note\n\n"), [])

    def test_main_adding_a_digested_file_drops_the_carry(self):
        skipped = self.kept_after_main_moves("common/src/main/scala/models/New.scala", "object New\n")
        self.assertEqual(len(skipped), 1)

    def test_main_changing_the_build_drops_the_carry(self):
        self.assertEqual(len(self.kept_after_main_moves("build.sbt", "x\n")), 1)

    def test_a_dropped_carry_says_why_it_is_stale(self):
        self.assertIn("stamps digest", self.kept_after_main_moves(IDENTITY_CODE, "val a = 2\n// note\n")[0][1])

    # ---- the inbox line
    def landed_why(self, **entry):
        d = A.waiting_state(self.r.path)[0]
        e = {"id": "e-landed", "seq": 1, "status": "waiting", "worktree": self.r.path, **entry}
        st = A.process_store(A.epoch_now)
        st.put_item("change", "e-landed", "waiting", A.change_item_fields(e))
        A.queue_verdict(A.CurrentStore(A.process_store, A.epoch_now), d, dict(e), "landed", "LANDED abc123 (queued e-landed, checked on main)",
                        code=0, landed_sha="abc123", pushed_at=1.0)
        return st.item("change", "e-landed")["data"]["why"]

    def test_the_landed_line_says_the_carry_was_dropped_and_the_stamps_bump(self):
        why = self.landed_why(carry_dropped=["c0ffee0123"])
        self.assertTrue(why.startswith("LANDED abc123"), why)
        self.assertIn("carry dropped, stamps bump", why)

    def test_the_landed_line_of_a_change_that_kept_its_carry_says_nothing_of_it(self):
        self.assertNotIn("carry", self.landed_why())

    def test_the_carry_tables_are_no_overlap(self):
        self.assertEqual(A.without_generated(self.r.path, [TABLE, RANGES, VERDICT, "worker/src/main/Code.scala"]),
                         ["worker/src/main/Code.scala"])

    # ---- A STEP'S OWN FILES HOLD NOTHING (overlapcheck.py; 2026-12-14: json-bodies-typed held behind lookups-intercepted
    # for their two carry commits alone)
    def lane(self, name, code_file, code, row):
        """A lane forked from main: its own code commit and the step's carry commit writing its row; its queue entry."""
        wt = self.r.worktree(name, branch=name, base=self.fork)
        self.r.write(code_file, code, at=wt)
        own = self.r.commit(f"{name}: its change", at=wt)
        self.r.write(TABLE, f"base\n{row}\n", at=wt)
        self.r.write(RANGES, f"{row} range\n", at=wt)
        carry = self.r.commit(SUBJECT, at=wt)
        return {"id": name, "seq": 1 if name == "older" else 2, "head": carry, "commits": [own, carry], "worktree": wt}

    def two_lanes(self):
        older = self.lane("older", IDENTITY_CODE, "val a = 2\n// note\n", "older's row")
        younger = self.lane("younger", "common/src/main/scala/models/Younger.scala", "object Younger\n", "younger's row")
        return older, younger

    def test_two_changes_sharing_only_their_carry_files_hold_nothing_and_assemble(self):
        older, younger = self.two_lanes()
        for strict in (False, True):
            with self.subTest(strict=strict):
                shared, conflict, _resolvable = A.overlap_of(self.r.path, older, younger, {}, strict=strict)
                self.assertEqual((shared, conflict), ([], None), "the step's own files are no overlap")
        sh(self.r.path, "git", "checkout", "-q", "--detach", "origin/main")
        skipped: list = []
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(A.pick(self.r.path, older["commits"], skipped=skipped))
            self.assertIsNone(A.pick(self.r.path, younger["commits"], skipped=skipped))
        self.assertTrue(os.path.exists(os.path.join(self.r.path, "common/src/main/scala/models/Younger.scala")))

    def test_a_row_the_assembled_batch_cannot_prove_bumps_the_stamps_never_carries(self):
        """The younger's row proves its digest over the fork; the batch puts it over the older's identity code, a base its
        proof is not for: the pick leaves the row out (its stamps bump), the older's own row kept."""
        older, younger = self.two_lanes()
        sh(self.r.path, "git", "checkout", "-q", "--detach", "origin/main")
        skipped: list = []
        with contextlib.redirect_stderr(io.StringIO()):
            for member in (older, younger):  # one pick a member, as the batch's assembly (waitingmerge.py)
                self.assertIsNone(A.pick(self.r.path, member["commits"], skipped=skipped))
        self.assertEqual(skipped, [(younger["head"], "main changed code its stamps digest since its base")])
        self.assertEqual(A.git(self.r.path, "show", f"HEAD:{TABLE}"), "base\nolder's row\n", "only the provable row")
        self.assertEqual(A.git(self.r.path, "show", f"HEAD:{RANGES}"), "older's row range\n")


if __name__ == "__main__":
    unittest.main()
