"""A RED WHOSE WORKFLOW IS GREEN ON MAIN CLOSES FULLY (the owner, 2026-12-21: "he should not have to intervene for reds that
resolve themselves"). Movies' red afc0be1f2e12 (Coupling exemptions): its fix was a library commit, so it sat fix-pending
(RED_WAITS_PIN); the dispatched run went green, but a waiting stage that sees its red gone is skipped and the next stage read the
pin wait as "its fix change None ended None" and re-offered the red (a fixer leased it again, `red status` listed it for an hour).
The same hour a stale observation (a run older than the one that cleared the red) opened a second spell one second after the
first was cleared."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from test_owner_ask import AskBase  # noqa: E402

KEY = "afc0be1f2e12"
O_R = "pawelkrupinski/movies"
OLD = {"number": 11, "databaseId": 50831639771}
GREEN = {"number": 14, "databaseId": 50850000000, "conclusion": "success", "headBranch": "main", "updatedAt": "2027-01-15T08:30:00Z"}


class ClosesWhenGreenTest(AskBase):
    def waiting_red(self):
        it = self.red(key=KEY, workflow="Coupling exemptions", job="slack", kind="test", red_kind="outside", last_run=OLD)
        fix = A.waits_pin_fix({"commit": "1e9bce5" + "0" * 33, "library": "ratchets"}, self.t[0])
        return A.red_move(self.st, it, "fix-pending", "waiting on library pin", data={"fix": fix}) or self.st.item("red", KEY)

    def tick(self, it):
        """One red tick over the gate observation `{}` (nothing red) and a snapshot whose newest run of the workflow is green."""
        return A.red_step(self.st, self.st.item("red", it["id"]), {}, {"latest": {"Coupling exemptions": GREEN}}, {}, None, O_R,
                          self.t[0], clock=case_context().clock, inbox=case_context().inbox,
                          link_reads=case_context().caches.link_reads, retired=case_context().caches.retired, runs=case_context().runs, sleeps=case_context().sleeps, looks=case_context().caches.main_looks)

    def test_a_red_waiting_on_its_pin_clears_when_the_workflow_is_green_and_its_lease_is_released(self):
        it = self.waiting_red()
        self.st.acquire(A.red_lease(KEY), "laptop:owner:outside-gate", 1800, 3600)
        self.tick(it)
        closed = self.st.item("red", KEY)
        self.assertEqual(closed["state"], "cleared", [h.get("outcome") for h in closed["data"].get("history") or []])
        self.assertFalse(A.lease_is_live(self.st.get(A.red_lease(KEY)), self.t[0]), "the lease of a cleared red is released")
        self.assertNotIn(KEY, A.red_active(self.st))
        said = [e for e in self.st.events(after=0, limit=5000)]
        self.assertFalse([e for e in said if "None ended None" in str(e)], "no None formatted into a user-facing line")

    def test_a_red_verifying_after_its_pin_was_reached_clears_on_the_green_run(self):
        """The dispatched run (#14) went green: the verifying red closes at the next tick, its lease released."""
        it = self.waiting_red()
        A.red_move(self.st, it, "fix-pending", "verifying", data={"fix": {"entry": None, "status": "verify", "at": self.t[0], "sha": "",
                   "verify_since": self.t[0], "verify": "dispatched Coupling exemptions on main to verify", "waited_on_pin": "1e9bce5"}})
        self.tick(it)
        self.assertIn(self.st.item("red", KEY)["state"], ("cleared", "verified"))

    def flake_verifying_on_its_pinned_fix(self):
        """afc0be1f2e12.2 as it stood live: the red was cleared from `offered`, red_flake_check read "no commit between can have
        fixed it" (the fix was a library commit, contained by a pin bump) and opened a FLAKE; the pin was reached and the
        workflow dispatched to verify."""
        it = self.red(key=KEY, workflow="Coupling exemptions", job="slack", kind="test", red_kind="flake", last_run=OLD)
        fix = {"entry": None, "status": "verify", "at": self.t[0], "sha": "", "verify_since": self.t[0], "waited_on_pin": "1e9bce5"}
        A.red_move(self.st, it, "fix-pending", "verifying", data={"fix": fix})
        return self.st.item("red", KEY)

    def test_a_flake_verifying_on_a_pinned_library_fix_is_verified_by_the_green_run_after_the_pin(self):
        it = self.flake_verifying_on_its_pinned_fix()
        self.st.acquire(A.red_lease(KEY), "laptop:owner:outside-gate", 1800, 3600)
        self.tick(it)
        self.assertEqual(self.st.item("red", KEY)["state"], "verified")
        self.assertFalse(A.lease_is_live(self.st.get(A.red_lease(KEY)), self.t[0]))

    def test_a_flake_without_a_pinned_fix_stays_a_flake_on_a_green_run(self):
        it = self.flake_verifying_on_its_pinned_fix()
        A.red_move(self.st, it, "fix-pending", "no pin", data={"fix": {"entry": None, "status": "verify", "sha": "", "at": self.t[0]}})
        self.tick(it)
        self.assertNotIn(self.st.item("red", KEY)["state"], ("cleared", "verified"), "a flake is ended by its fix, never by a green run alone")

    def test_the_lapse_of_a_green_reds_lease_is_never_an_owner_ask(self):
        it = self.waiting_red()
        self.st.acquire(A.red_lease(KEY), "laptop:owner:outside-gate", 1800, 3600)
        self.tick(it)
        self.assertEqual(self.st.item("red", KEY)["state"], "cleared")
        self.t[0] += 3 * 3600  # far past the lease's lapse
        self.assertEqual(self.owner_asks(), [])

    def owner_asks(self):
        return [e for e in self.st.events(after=0, limit=5000) if e["kind"] in ("red.ask", "red.blocked-external")]


class OwnerWordsKeptTest(AskBase):
    def test_the_release_tag_cut_spares_the_owners_quoted_decision_and_cuts_agentctls_own_words(self):
        """e6bba071 cut every release tag out of an ask, the owner's own answer shown back ("released as v0.25.2") included."""
        answer = "done: released as v0.25.2 (c3edfa2, v0.25.1 was taken); movies bump in flight"
        it = self.red(key=KEY, workflow="Coupling exemptions", job="slack", kind="test", red_kind="outside", last_run=OLD,
                      decision={"answer": answer, "question": "tag v0.25.1 and push", "status": "failed", "at": self.t[0]})
        question = (f"you decided {answer[:200]!r}; the action failed: the pin is v0.20.0. Decide again (you were asked: tag v0.25.1 and push)")
        _decided, shown = A.standing_outcome(self.st, it, {}, None, question)
        self.assertIn(answer, shown, "the owner's decision is shown back as he gave it")
        self.assertNotIn("v0.20.0", shown)
        self.assertNotIn("tag v0.25.1", shown)


if __name__ == "__main__":
    unittest.main()
