"""THE OWNER IS ASKED ONCE (the owner, 2026-12-21: "why do I keep having to intervene? fix the root cause so I won't have
to"). Movies' red afc0be1f2e12 (Coupling exemptions #9 -> #10 -> #11): a crash in the vendored ratchets library, fixed by
library commit 1e9bce5 and a consumer bump. The owner was asked FIVE times: the publish-external ask, then each fixer
saying "not yet" (GAVE UP while the bump was in CI parity, NOT LANDED when the bump's queue entry was refused) came back
as "you decided X; the action failed: Y. Decide again". A "not yet" is no failure of the owner's decision, and a library
red has its own route: this replays that red's real sequence of fixer verdicts (their words as they were released) and
answers each question the owner is asked with his real answer, in order."""
import os, subprocess, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from test_vault_block import VaultBase  # noqa: E402

KEY = "afc0be1f2e12"
FIX = "1e9bce5" + "0" * 33
LINE = ("Exception in thread \"main\" java.lang.IllegalStateException: couplingExemptionSlack: the measure rules name no "
        "controller-type and route interpreters")
# 11:12Z, the first verdict: its diagnosis names the vendored library in words, no path
DIAGNOSED = ("DIAGNOSED: Coupling exemptions #9 (red afc0be1f2e12): the vendored ratchets library's ExemptionSlackReport "
             "throws when measure-rules.tsv names no controller rows, which its own rules allow and movies has none of; the "
             "library fix is committed as a164b2c on library branch slack-no-controllers (spec fails before, 17/17 pass "
             "after); decide[publish-external]: push that branch to github.com/pawelkrupinski/ratchets and tag v0.25.1, so "
             "movies can sync to it.")
# the same ask, worded so no text names the library: only the owner can see it is one
DIAGNOSED_UNNAMED = ("DIAGNOSED: Coupling exemptions #9 (red afc0be1f2e12): ExemptionSlackReport throws when "
                     "measure-rules.tsv names no controller rows; the fix is committed as a164b2c on branch "
                     "slack-no-controllers; decide[publish-external]: push that branch to github.com/pawelkrupinski/x and "
                     "tag v0.25.1.")
THEN = [  # every later verdict, in order, as released
    "NOT STARTED: ended with no LANDED / GAVE UP line (session c1b22285: working)",
    "GAVE UP: Coupling exemptions #10 (red afc0be1f2e12) can't be verified yet: main still vendors ratchets v0.20.0, and "
    "the only bump lane (`ratchets-bump-v0.26.1`, which contains the fix) has no commit and nothing queued; once the bump "
    "lands I re-dispatch `coupling-exemptions.yml` on main.",
    "GAVE UP: Coupling exemptions #10 (red afc0be1f2e12) is waiting on your instruction: the v0.26.1 bump has no commit "
    "and main still vendors v0.20.0; I'll re-dispatch `coupling-exemptions.yml` on main once main's `VENDORED.tsv` says "
    "v0.26.1.",
    "WAITS ON a25fa68b20 (red afc0be1f2e12): the v0.26.1 bump carrying the slack-report fix isn't on main yet; its first "
    "queue entry failed precheck (script tests), and its lane re-lands it and then re-dispatches Coupling exemptions.",
    "NOT LANDED: Coupling exemptions #10 (red afc0be1f2e12) still crashes on main's v0.20.0 library: the v0.26.1 bump "
    "commit a25fa68b20 is not queued (entry 20261221-140921-movies-ratchets-v0.26.1-541909 was cancelled when the "
    "precheck's script tests failed), so it can't land until the \"Code complexity stats cleanup\" lane fixes that "
    "failure and re-lands it.",
]
LAST = (f"WAITS ON {FIX[:7]} (library ratchets): main still vendors ratchets v0.20.0, where `ExemptionSlackReport` crashes "
        "when no controller rows are named. Coupling exemptions #11 (red afc0be1f2e12) is fixed once the v0.26.4 bump "
        "reaches main.")
ANSWERS = [  # the owner's answers, in the order he gave them
    "done: released as v0.25.2 (c3edfa2, v0.25.1 was taken); movies bump to v0.25.2 in flight, re-dispatch Coupling "
    "exemptions after it lands — do not push or tag anything",
    "wait: the fix ships in the movies ratchets bump to v0.26.1 (lane 'Code complexity stats cleanup', CI parity run "
    "50800417517, then agentctl land). Take no action until main's vendor/ratchets/VENDORED.tsv says v0.26.1",
    "wait: bump commit a25fa68b20 is queued (entry 20261221-140921-movies-ratchets-v0.26.1-541909); after it lands, the "
    "'Code complexity stats cleanup' session re-dispatches coupling-exemptions.yml. No action",
    f"library red: WAITS ON {FIX[:7]} (library ratchets) -- the ExemptionSlackReport fix, contained in v0.26.4",
]


class ReplayTest(VaultBase):
    def coupling_red(self, **extra):
        return self.red(key=KEY, workflow="Coupling exemptions", job="slack", kind="test", line=LINE, red_kind="outside",
                        repo="pawelkrupinski/movies", last_run={"number": 9, "databaseId": 50786083016}, **extra)

    def asked(self):
        return [e for e in self.st.events(after=0, limit=5000) if e["kind"] == "red.blocked-external"]

    def answer_if_asked(self, it, answers):
        """The owner, when the red waits on him: his next real answer, the red offered again as the tick does."""
        if it["state"] != "blocked-external":
            return it
        rc, out = A.red_decide(self.st, "pawelkrupinski/movies", KEY, answers.pop(0), runs=case_context().runs)
        self.assertEqual(rc, 0, out)
        return A.red_offer(self.st, self.st.item("red", it["id"]), "its block ended (RELEASED: DECIDED by the owner)")

    def replay(self, first):
        answers, it = list(ANSWERS), self.coupling_red()
        for outcome in [first] + THEN + [LAST]:
            if it["state"] == "fix-pending":
                break
            it, _acts = self.launch(it, outcome=outcome, minutes=20)
            it = self.answer_if_asked(it, answers)
        return it

    def pending(self, it, pins, gone=False):
        facts = {"entries": [], "landed": [], "repo": None}
        return A.FixPending(self.st, it, it["data"]["fix"], gone, {} if gone else None, {}, facts, None,
                            "pawelkrupinski/movies", self.t[0], inbox=case_context().inbox, runs=case_context().runs,
                            pins=pins, looks=case_context().caches.main_looks).run()

    def library(self):
        """The ratchets library's history as a real repository (v0.20.0, the fix, v0.26.4 released LATER), read through the
        real GitLibraryPins mirror: 2026-12-21, the pin moved to v0.26.4 and the unfetched clone could not compare it."""
        lib = os.path.join(self.tmp.name, "ratchets")
        os.makedirs(lib)
        git = lambda *a: subprocess.run(["git", "-C", lib, *a], check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q", "-b", "main")
        commit = lambda m: (git("commit", "-q", "--allow-empty", "-m", m), git("rev-parse", "HEAD"))[1]
        return lib, commit, commit("v0.20.0"), commit("ExemptionSlackReport: no controller rows is no crash")

    def waits_then_clears(self, it):
        """Parked on the library pin: waits quietly while movies pins v0.20.0, re-runs once the pin contains the fix (the
        v0.26.4 commit, made after the mirror was: fetched), and clears when that run is green."""
        self.assertEqual((it["state"], it["data"]["fix"]["status"]), ("fix-pending", A.RED_WAITS_PIN))
        lib, commit, old, fix = self.library()
        self.st.update_item("red", it["id"], it["version"], {"fix": {**it["data"]["fix"], "commit": fix}})
        it = self.st.item("red", it["id"])
        pins = A.GitLibraryPins(os.path.join(self.tmp.name, "mirrors"))
        pins.pin = lambda consumer, library: pinned[0]
        pinned = [A.Pin("v0.20.0", old)]
        with mock.patch.dict(A.LIBRARIES, {"ratchets": A.Library(os.path.join(self.tmp.name, "no-checkout"), lib)}):
            self.assertEqual(self.pending(it, pins), [])
            self.assertEqual(self.st.item("red", it["id"])["data"]["fix"]["unread_since"], None, "read: not contained")
            pinned[0] = A.Pin("v0.26.4", commit("v0.26.4"))  # the bump lands, pinning a commit the mirror lacks
            self.dispatched_then_cleared(it, pins)

    def dispatched_then_cleared(self, it, pins):
        dispatched = []
        orig = A.red_verify_dispatch
        A.red_verify_dispatch = lambda *a: dispatched.append(a[2]) or f"dispatched {a[2]} on main"
        try:
            self.pending(self.st.item("red", it["id"]), pins)
        finally:
            A.red_verify_dispatch = orig
        it = self.st.item("red", it["id"])
        self.assertEqual((dispatched, it["data"]["fix"]["status"]), (["Coupling exemptions"], "verify"))
        self.t[0] += 600  # the re-dispatched run is green: the red no longer observed
        self.pending(it, pins, gone=True)
        self.assertTrue(A.is_terminal("red", self.st.item("red", it["id"])["state"]), self.st.item("red", it["id"])["state"])

    def test_a_library_red_named_in_words_never_reaches_the_owner(self):
        it = self.replay(DIAGNOSED)
        self.assertEqual(len(self.asked()), 0, [e["refs"].get("verdict", "")[:200] for e in self.asked()])
        self.waits_then_clears(it)

    def test_one_the_owner_alone_saw_as_a_library_red_is_asked_once_and_every_not_yet_after_his_answer_is_no_ask(self):
        it = self.replay(DIAGNOSED_UNNAMED)
        self.assertEqual(len(self.asked()), 1, [e["refs"].get("verdict", "")[:200] for e in self.asked()])
        self.waits_then_clears(it)

    def test_a_decision_block_of_a_library_red_standing_from_before_lapses_at_the_tick_and_goes_to_its_route(self):
        """R2: a library red already blocked on the owner when the library routing was deployed (15:00Z; its re-ask at
        15:21Z) is re-classified at the next tick, never left asking."""
        it = self.coupling_red(diagnosis=DIAGNOSED[len("DIAGNOSED: "):])
        self.st.acquire(A.block_lease(KEY), f"owner:{A.DECISION_CAUSE}", A.BLOCK_TTL, A.BLOCK_MAX, progress="p",
                        meta={"kind": "block", "decision": True, "cause": A.DECISION_CAUSE, "keys": [KEY],
                              "category": "publish-external", "decide": "push that branch and tag a new release",
                              "question": "push that branch and tag a new release", "text": "WAITING ON YOU: push",
                              "probed_at": self.t[0]})
        it = A.red_move(self.st, it, "blocked-external", "blocked", data={"block": A.block_lease(KEY)})
        lines = self.tick_blocks()
        self.assertTrue(any("a library red (ratchets)" in x for x in lines), lines)
        self.step(it)
        it = self.st.item("red", it["id"])
        self.assertEqual((it["state"], it["data"].get("block")), ("offered", None))
        self.assertIn("ratchets-bump", it["data"]["diagnosis"])

    def test_a_library_reds_wait_on_a_consumer_commit_goes_back_to_wait_on_the_library_commit(self):
        """R3: `WAITS ON a25fa68b20` named a movies bump commit, whose queue entry was then refused: the wait could only
        fail. The fixer is sent back to wait on the library's commit, which no refused entry supersedes."""
        it = self.coupling_red(diagnosis=DIAGNOSED[len("DIAGNOSED: "):])
        it, _acts = self.launch(it, outcome=THEN[3])
        self.assertEqual(it["state"], "offered")
        self.assertIn("never a consumer bump commit", it["data"]["diagnosis"])
        self.assertEqual(self.asked(), [])


class NotYetTest(VaultBase):
    """R1 beyond library reds: a decided red's "not yet" goes back to its fixer, the decision kept; the owner is told the
    action failed only once the decision is a day old and still not done."""

    def decided(self):
        return self.red(key="nk", decision={"answer": "release it once the stamp lands", "question": "publish the release?",
                                            "status": "in-progress", "category": "publish-external", "at": self.t[0]})

    def test_a_not_yet_inside_a_day_is_its_fixers_and_after_a_day_the_owners_once(self):
        it, _acts = self.launch(self.decided(), outcome="GAVE UP: the stamp is not on main yet; I release once it lands")
        self.assertEqual((it["state"], it["data"]["decision"]["status"]), ("offered", "in-progress"))
        self.assertIn("NOT YET IS NO FAILURE", it["data"]["diagnosis"])
        self.assertIn("THE OWNER DECIDED", A.fixer_prompt({**it["data"], "run": it["data"]["last_run"]}, "/w", "brief"))
        self.t[0] += A.RED_DECISION_PATIENCE
        it, _acts = self.launch(it, outcome="NOT LANDED: the stamp still is not on main")
        self.assertEqual(it["state"], "blocked-external")
        self.assertIn("you decided 'release it once the stamp lands'; the action failed", A.red_block_of(it, self.st)["meta"]["text"])

    def test_a_not_yet_asking_the_owner_in_an_owner_only_category_asks_him(self):
        it, _acts = self.launch(self.decided(), outcome="GAVE UP: the release needs a signing key; decide[money-credentials]: "
                                                        "issue the release signing key")
        self.assertEqual(it["state"], "blocked-external")
        self.assertIn("issue the release signing key", A.red_block_of(it, self.st)["meta"]["text"])


if __name__ == "__main__":
    unittest.main()
