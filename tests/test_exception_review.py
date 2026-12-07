"""THE EXCEPTION REVIEW (lib/agentctl/exceptionescapes.py, exceptionreview.py, exceptionverdict.py; the owner, 2026-12-07:
"make agentctl kick off an agent reviewing each future exception (and possibly sending it back for rework)", and the
escapes reach him as a notice). A landed movies commit whose final trailer block admits a ratchet rise (`Design:`,
`Coupling:`, ...) or that adds an exception-table row is one case of its landing batch's review; one Sonnet reviewer per
batch on the escalation rails answers ACCEPT or REWORK per commit; a REWORK goes to its lander (or a fixer), every verdict
to the owner as a notice. e2c8da09aa ("the dispatch methods only construct clients and decide nothing", 5 avoidable
mixed rows) and 21468c5816 (its own mixed and effect rows frozen instead of the Files seam) are the cases it exists for."""
import argparse, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from fake_probes import registry  # noqa: E402
from test_escalations import FakeLauncher  # noqa: E402

E2C8_REASON = ("the dispatch methods only construct clients and decide nothing; the effect is the clients' own detail "
               "fetch, the same shape as boxOfficeScraper's existing row")
E2C8_TSV = "\n".join(["# metric\trow\tbefore\tafter\tchange"] + [
    f"mixed\tscrapers/src/main/scala/services/cinemas/UkScraperCatalog.scala:UkScraperCatalog.{m}\t-\t10\tmeasured"
    for m in ("htmlSiteScraper", "originScraper", "ownPageScraper", "ownSiteScraper", "pageReadScraper")] + [
    "mixed\tscrapers/x.scala:X.gone\t4\t3\tfell", "fanout\tservices.Y\t9\t9\tmoved",
    "# total\tmetric\trows-before\trows-after\tsum-before\tsum-after\tover-before\tover-after\tlimit",
    "total\tmixed\t102\t107\t418\t464\t102\t107\t0"])


def commit(sha, trailers=None, paths=(), subject="a change"):
    return A.LandedCommit(sha, "p" + sha, subject, {k: tuple(v) for k, v in (trailers or {}).items()}, tuple(paths))


class EscapeDecisionTest(unittest.TestCase):
    """The pure decisions: which escapes count, what is skipped, and what a verdict does."""

    def test_every_escape_trailer_counts_with_its_reason(self):
        c = commit("a1", {"Design": [E2C8_REASON], "Coupling": ["exempt Foo — a pipeline stage needing its six collaborators"],
                          "Length": ["a data table"], "Rework-Of": ["abc1234"]})
        self.assertEqual([e["trailer"] for e in A.escapes_of(c)], ["Design", "Coupling", "Length"])
        self.assertEqual(A.escapes_of(c)[0]["reason"], E2C8_REASON)

    def test_the_mechanically_proved_escapes_are_skipped(self):
        """A split (movies' split rule re-measures each piece), a Pure-Move commit (pure-move-check proved it), a move."""
        self.assertEqual(A.escapes_of(commit("a2", {"Coupling": ["split of MovieService into MovieReads, MovieWrites"]})), [])
        self.assertEqual(A.escapes_of(commit("a3", {"Pure-Move": ["verified"], "Coupling": ["exempt X — why"]})), [])
        self.assertFalse(A.worth_reading(commit("a3", {"Pure-Move": ["verified"]}, ["test/resources/design-exemptions.tsv"])))
        self.assertFalse(A.worth_reading(commit("a4", {}, ["web/src/main/scala/A.scala"])))
        self.assertTrue(A.worth_reading(commit("a5", {}, ["test/resources/coupling-exemptions.tsv"])))

    def test_only_rows_frozen_or_raised_are_evidence_never_a_fall_a_move_or_a_total(self):
        rows = A.risen_rows(E2C8_TSV)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r.startswith("mixed scrapers/src/main/scala/services/cinemas/UkScraperCatalog.scala:") for r in rows))
        self.assertIn("- -> 10 (measured)", rows[0])

    def test_a_table_row_is_one_the_commit_added_and_the_rules_table_counts_only_adapter_rows(self):
        before = "# kind\tkey\tadded\twhy\nclass\tA\t2026-11-01\told why\n"
        after = before + "class\tB\t2026-12-07\ta pipeline stage that sequences its evidence and solver\n"
        self.assertEqual(A.table_escape_rows("test/resources/coupling-exemptions.tsv", before, after),
                         ["coupling-exemptions.tsv: class\tB\t2026-12-07\ta pipeline stage that sequences its evidence and solver"])
        self.assertEqual(A.table_escape_rows("test/resources/coupling-exemptions.tsv", after, before), [], "a fall")
        rules = "limit\tcognitive\t10\n"
        self.assertEqual(A.table_escape_rows(A.ADAPTER_RULES, rules, rules + "limit\tfanout\t9\nadapter\tpy\tscripts/x.py\tfiles\n"),
                         ["design-rules.tsv: adapter\tpy\tscripts/x.py\tfiles"])

    def test_a_case_needs_an_escape_and_a_trailerless_table_row_is_one(self):
        self.assertIsNone(A.review_case(commit("b1"), ["mixed x: - -> 4 (new)"], []))
        case = A.review_case(commit("b2", {"Design": [E2C8_REASON]}), A.risen_rows(E2C8_TSV), [])
        self.assertEqual((case["sha"], len(case["rows"]), case["escapes"][0]["trailer"]), ("b2", 5, "Design"))
        keep = A.review_case(commit("b3", {}, ["test/resources/shell-keeps.tsv"]), [], ["shell-keeps.tsv: keep\tx.sh"])
        self.assertEqual(keep["escapes"], [{"trailer": A.TABLE_ROW, "reason": "the row's own why"}])

    def test_a_verdict_maps_to_its_action(self):
        self.assertEqual(A.verdict_action("ACCEPT", False), A.TO_RECORD)
        self.assertEqual(A.verdict_action("ACCEPT", True), A.TO_RECORD)
        self.assertEqual(A.verdict_action("REWORK", True), A.TO_LANDER)
        self.assertEqual(A.verdict_action("REWORK", False), A.TO_FIXER, "its lander's session is gone: escalate means autofix")

    def test_a_verdict_is_refused_without_a_specific_why_or_a_rework_without_its_fix(self):
        case = {"sha": "c1", "escapes": []}
        self.assertIn("20+", A.verdict_refusal(case, "ACCEPT", "ok", ""))
        self.assertIn("--fix", A.verdict_refusal(case, "REWORK", "each arm holds a lambda that decides", ""))
        self.assertIsNone(A.verdict_refusal(case, "ACCEPT", "the arms are straight dispatch on a pure plan", ""))
        self.assertIn("decided already", A.verdict_refusal({**case, "verdict": {"verdict": "ACCEPT", "why": "x"}}, "ACCEPT", "x" * 30, ""))
        self.assertIn("no such commit", A.verdict_refusal(None, "ACCEPT", "x" * 30, ""))

    def test_the_log_is_read_with_reasons_that_hold_commas(self):
        sep = "\x1f"
        values = [E2C8_REASON + "\x1dsecond, with a comma", "", "", "", "", "", "", "", ""]
        text = "\x1e" + sep.join(["sha1", "par1 par2", "Record the rows", *values]) + sep + "\n\ntest/resources/a.tsv\nweb/b.scala\n"
        [c] = A.parse_log(text)
        self.assertEqual((c.sha, c.parent, c.subject), ("sha1", "par1", "Record the rows"))
        self.assertEqual(c.trailers, {"Design": (E2C8_REASON, "second, with a comma")})
        self.assertEqual(c.paths, ("test/resources/a.tsv", "web/b.scala"))
        self.assertEqual(A.parse_log("\x1e" + sep.join(["root", "", "s", *values]) + sep), [], "a root commit")

    def test_a_rework_of_trailer_names_the_sent_back_commit(self):
        reworks = [{"id": "rw-1", "data": {"sha": "abcdef1234567"}}, {"id": "rw-2", "data": {"sha": "0123456789"}}]
        self.assertEqual(A.reworks_closed(("abcdef1",), reworks), ["rw-1"])
        self.assertEqual(A.reworks_closed(("abc",), reworks), [], "fewer than 7 hex names nothing")


class EscalationRowsTest(unittest.TestCase):
    def test_a_review_escalates_per_slot_under_its_one_row_at_once_to_a_movies_sonnet(self):
        cond = {"kind": "EXCEPTION_REVIEW", "key": "exception-review-2", "text": "Design: the vault reader's credential"}
        self.assertEqual(A.escalation_kind(cond), "EXCEPTION_REVIEW:2")
        route = A.escalation_route(cond)
        self.assertEqual((route.mode, route.repo, route.model, route.after), (A.TO_AGENT, "movies", "sonnet", 0),
                         "a commit's words (vault, credential) are quoted data, never the owner's ask")
        self.assertEqual(A.escalation_route({"kind": "EXCEPTION_REWORK", "key": "exception-rework-rw-1", "text": "x"}).repo, "movies")

    def test_every_notice_kind_declares_its_remedy_and_reaches_its_audience(self):
        for kind, remedy in A.NOTICE_REMEDIES.items():
            self.assertRegex(remedy, r"^(fixer: \S|human: \[[a-z-]+\] \S)", kind)
        self.assertEqual(A.inbox_kind("EXCEPTION REVIEWED: abc: REWORK -- why"), "EXCEPTION_REVIEWED")
        self.assertEqual(A.inbox_kind("REWORK NOTICE: abc"), "REWORK_NOTICE")
        self.assertEqual(A.inbox_kind("REWORK: the exception review"), "REWORK")
        self.assertEqual(sorted(A.NOTICE_REMEDIES), ["EXCEPTION_REVIEWED", "REWORK", "REWORK_NOTICE"])
        self.assertIn("EXCEPTION_REVIEWED", A.ALERT_OWNER_KINDS)
        self.assertIn("REWORK", A.ALERT_AUTHOR_KINDS)


class MemoryHistory:
    """The movies clone the scan reads (exceptionhistory.py MoviesHistory), in memory: a line of commits, the files of
    each and the ratchet diff of each."""

    def __init__(self):
        self.log, self.files, self.tsv = ["c0"], {}, {}
        self.landed = {}

    def land(self, sha, trailers=None, paths=(), tsv="", files=None, subject="a change"):
        self.landed[sha] = A.LandedCommit(sha, self.log[-1], subject, {k: tuple(v) for k, v in (trailers or {}).items()},
                                          tuple(paths) + tuple(files or {}))
        for path, text in (files or {}).items():
            self.files[(sha, path)] = text
        self.tsv[sha] = tsv
        self.log.append(sha)

    def main(self):
        return self.log[-1]

    def contains(self, ancestor, descendant):
        return ancestor in self.log and self.log.index(ancestor) <= self.log.index(descendant)

    def commits(self, since, main):
        return [self.landed[s] for s in self.log[self.log.index(since) + 1:self.log.index(main) + 1]]

    def text_at(self, ref, path):
        if (ref, path) in self.files:
            return self.files[(ref, path)]
        earlier = self.log[:self.log.index(ref)] if ref in self.log else []
        return next((self.files[(s, path)] for s in reversed(earlier) if (s, path) in self.files), "")

    def ratchet_rows(self, parent, sha):
        return self.tsv.get(sha, ""), ""


class GitHistoryTest(unittest.TestCase):
    """The leaf over a real movies-shaped clone: main's commits with their final-block trailers (a reason holding commas,
    two values of one trailer) and paths, a table's text at a commit, and movies' ratchet diff run in the clone."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "movies")
        self.git("init", "-q", "-b", "main", self.repo, cwd=self.tmp.name)
        self.write("scripts/ratchet_diff_cli.py", "import sys\nprint('mixed\\tA.scala:A.f\\t-\\t4\\tnew\\t' if False else "
                   "'mixed\\tA.scala:A.f\\t-\\t4\\tnew')\nprint(sys.argv[1])\n")
        self.base = self.commit("base")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, rel, text):
        os.makedirs(os.path.dirname(os.path.join(self.repo, rel)), exist_ok=True)
        with open(os.path.join(self.repo, rel), "w") as f:
            f.write(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        self.git("update-ref", f"refs/remotes/{A.remote()}/main", "HEAD")
        return self.git("rev-parse", "HEAD")

    def test_it_reads_the_commits_their_trailers_and_paths_a_tables_text_and_the_ratchet_diff(self):
        self.write("test/resources/coupling-exemptions.tsv", "class\tB\t2026-12-07\twhy\n")
        sha = self.commit("Freeze the rows\n\nBody.\n\nDesign: one edge, reads the clock, the mount table and files\n"
                          "Design: second reason\nCoupling: split of X into A, B\nCo-Authored-By: C <c@x>")
        history = A.GitHistory(self.repo)
        self.assertEqual(history.main(), sha)
        self.assertTrue(history.contains(self.base, sha))
        [c] = history.commits(self.base, sha)
        self.assertEqual((c.sha, c.parent, c.subject), (sha, self.base, "Freeze the rows"))
        self.assertEqual(c.trailers, {"Design": ("one edge, reads the clock, the mount table and files", "second reason"),
                                      "Coupling": ("split of X into A, B",)})
        self.assertEqual(c.paths, ("test/resources/coupling-exemptions.tsv",))
        self.assertEqual((history.text_at(self.base, c.paths[0]), history.text_at(sha, c.paths[0])), ("", "class\tB\t2026-12-07\twhy\n"))
        tsv, why = history.ratchet_rows(self.base, sha)
        self.assertEqual((A.risen_rows(tsv), why), (["mixed A.scala:A.f: - -> 4 (new)"], ""))
        self.assertIn(f"{self.base}..{sha}", tsv)


class ExceptionReviewFlowTest(unittest.TestCase):
    """The orchestration over a real store, an in-memory movies history, the escalation dispatcher's fake launcher and
    the test's inbox: scanned, reviewed, decided, sent back, re-landed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {"AGENTCTL_RECOVERY_DIR": os.path.join(self.tmp.name, "rec"),
                    "AGENTCTL_STATE_ROOT": os.path.join(self.tmp.name, "state"),
                    "AGENTCTL_INBOX_DIR": os.path.join(self.tmp.name, "inbox")}
        for k, v in self.env.items():
            self.addCleanup(lambda k=k, old=os.environ.get(k): os.environ.__setitem__(k, old) if old is not None else os.environ.pop(k, None))
            os.environ[k] = v
        self.t = [1_800_000_000.0]
        self.st = A.Store(path=os.path.join(self.tmp.name, "store.db"), clock=lambda: self.t[0])
        self.history = MemoryHistory()
        self.launcher = FakeLauncher(os.path.join(self.tmp.name, "movies"))
        saved_dirty, A.mark_gate_dirty = A.mark_gate_dirty, lambda: None
        self.addCleanup(lambda: setattr(A, "mark_gate_dirty", saved_dirty))
        self.lander = {"session": "sess-orch", "agent": "sub-1", "worktree": "/wt/lane", "claude_pid": 4242}
        self.alive = [True]
        self.tick()  # the first scan: the cursor only

    def tick(self, width=1, after=60):
        self.t[0] += after
        return A.tick_exception_reviews(self.st, self.history, self.t[0], width, inbox=case_context().inbox)

    def verdict(self, review, sha, verdict, why, fix=""):
        a = argparse.Namespace(review=review, sha=sha, verdict=verdict, why=why, fix=fix)
        return A.give_verdict(self.st, a, self.t[0], "reviewer-1", lambda sha: (self.lander, self.alive[0]))

    def recheck(self):
        A.recovery_recheck("exception_reviewed", self.st, registry(A, store=self.st), case_context().inbox)
        A.recovery_recheck("exception_reworked", self.st, registry(A, store=self.st), case_context().inbox)

    def conditions(self, kind):
        return [c for c in A.open_conditions(self.st) if c["kind"] == kind]

    def owner_notices(self):
        A.project_events(self.st)
        return [e for e in A.inbox_entries() if e["kind"] in ("EXCEPTION_REVIEWED", "REWORK_NOTICE")]

    def land_e2c8(self, sha="e2c8da09aa11"):
        self.history.land(sha, {"Design": [E2C8_REASON]}, ["test/resources/scala-mixed-baseline.tsv"], E2C8_TSV,
                          subject="Record the catalogue dispatch rows")

    def test_the_first_scan_reads_no_history_and_a_batch_without_escapes_opens_nothing(self):
        self.assertEqual(self.st.items("exception-review"), [])
        self.history.land("plain1", {}, ["web/a.scala"])
        self.history.land("split1", {"Coupling": ["split of X into A, B"]})
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.st.items("exception-review"), [])

    def test_one_landing_batch_is_one_review_and_one_reviewer_per_slot(self):
        self.land_e2c8()
        self.history.land("keep01", {}, files={"test/resources/shell-keeps.tsv": "keep\tscripts/x.sh\t2026-12-07\twhy\n"})
        out = self.tick()
        [review] = self.st.items("exception-review")
        self.assertEqual((review["state"], [c["sha"] for c in review["data"]["cases"]]), ("reviewing", ["e2c8da09aa11", "keep01"]))
        self.assertTrue(any("2 commit(s) with escapes" in x for x in out), out)
        [cond] = self.conditions("EXCEPTION_REVIEW")
        self.assertEqual(cond["key"], "exception-review-1")
        self.assertIn("UkScraperCatalog.htmlSiteScraper", cond["text"])
        self.assertIn("compute, then commit", cond["text"])
        self.land_e2c8("second12345")
        self.tick()
        self.assertEqual([it["state"] for it in self.st.items("exception-review")], ["reviewing", "pending"], "the knob: 1 at once")
        self.tick(width=2)
        self.assertEqual(sorted(c["key"] for c in self.conditions("EXCEPTION_REVIEW")), ["exception-review-1", "exception-review-2"])

    def test_the_knob_at_zero_reviews_nothing(self):
        self.land_e2c8()
        self.tick(width=0)
        self.assertEqual([it["state"] for it in self.st.items("exception-review")], ["pending"])
        self.assertEqual(self.conditions("EXCEPTION_REVIEW"), [])

    def test_end_to_end_a_reviewer_is_dispatched_accepts_the_owner_is_told_and_the_escalation_clears(self):
        self.land_e2c8()
        self.tick()
        acts = A.escalation_pass(self.st, self.t[0], self.launcher, inbox=case_context().inbox)
        self.assertTrue(any("DISPATCHED" in x for x in acts), acts)
        [start] = self.launcher.starts
        self.assertEqual((start["kind"], start["model"]), ("EXCEPTION_REVIEW:1", "sonnet"))
        self.assertIn("REVIEW ONLY", start["prompt"])
        self.assertIn("agentctl exception verdict er-", start["prompt"])
        rid = self.st.items("exception-review")[0]["id"]
        self.assertEqual(self.verdict(rid, "e2c8", "ACCEPT", "ok")[0], 1, "a why that says nothing is refused")
        code, msg = self.verdict(rid, "e2c8", "ACCEPT", "each arm is straight dispatch on the catalogue's pure plan")
        self.assertEqual(code, 0, msg)
        self.assertEqual(self.st.item("exception-review", rid)["state"], "decided")
        [notice] = self.owner_notices()
        self.assertEqual(A.alert_audience(notice), "owner")
        self.assertIn("EXCEPTION REVIEWED: e2c8da09aa", notice["verdict"])
        self.assertIn(": ACCEPT -- each arm is straight dispatch", notice["verdict"])
        self.assertIn("Design: the dispatch methods only construct", notice["verdict"])
        self.recheck()
        self.assertEqual(self.conditions("EXCEPTION_REVIEW"), [])
        acts = A.escalation_pass(self.st, self.t[0] + 60, self.launcher, inbox=case_context().inbox)
        self.assertTrue(any("CLEARED" in x for x in acts), acts)
        self.assertEqual(self.st.item("exception-review", rid)["data"]["cases"][0]["verdict"]["verdict"], "ACCEPT",
                         "an ACCEPT is kept on the review: `agentctl exception --all` lists it as reviewed")

    def test_a_rework_goes_to_its_live_lander_and_a_rework_of_landing_closes_it(self):
        self.land_e2c8()
        self.tick()
        rid = self.st.items("exception-review")[0]["id"]
        code, msg = self.verdict(rid, "e2c8", "REWORK", "each arm holds a lambda that decides the client's detail read",
                                 "lift the per-site choice into a pure plan and keep the arms as constructors")
        self.assertEqual(code, 0, msg)
        [rw] = self.st.items("rework")
        self.assertEqual((rw["state"], rw["data"]["sha"]), ("open", "e2c8da09aa11"))
        A.project_events(self.st)
        by = {e["kind"]: e for e in A.inbox_entries() if e["kind"] in ("REWORK", "REWORK_NOTICE", "EXCEPTION_REVIEWED")}
        self.assertEqual(set(by), {"REWORK", "REWORK_NOTICE", "EXCEPTION_REVIEWED"})
        self.assertEqual((by["REWORK"]["owner"], A.alert_audience(by["REWORK"])), ("sess-orch", "author"))
        self.assertIn("Rework-Of: e2c8da09aa", by["REWORK"]["verdict"])
        self.assertIn("sent back to its lander, subagent sub-1", by["EXCEPTION_REVIEWED"]["verdict"])
        self.assertEqual(self.conditions("EXCEPTION_REWORK"), [], "a live lander: no fixer yet")
        self.history.land("fix0001", {"Rework-Of": ["e2c8da09aa"]})
        self.assertTrue(any("re-landed by fix0001" in x for x in self.tick()))
        self.assertEqual(self.st.item("rework", rw["id"])["state"], "reworked")

    def test_a_rework_whose_lander_is_gone_or_silent_goes_to_a_fixer(self):
        self.land_e2c8()
        self.land_e2c8("other1234567")
        self.tick()
        rid = self.st.items("exception-review")[0]["id"]
        self.alive[0] = False
        self.verdict(rid, "e2c8", "REWORK", "each arm holds a lambda that decides the client's detail read",
                     "lift the per-site choice into a pure plan and keep the arms as constructors")
        self.assertEqual(self.st.item("rework", "rw-e2c8da09aa11")["state"], "fixing")
        self.tick()  # the tick asks for its fixer
        [cond] = self.conditions("EXCEPTION_REWORK")
        self.assertIn("THE FIX: lift the per-site choice", cond["text"])
        self.assertEqual(self.st.item("rework", "rw-e2c8da09aa11")["state"], "fixing")
        self.assertEqual(self.st.item("exception-review", rid)["state"], "reviewing", "one commit still undecided")
        self.alive[0] = True
        self.verdict(rid, "other", "REWORK", "the same lambda-in-arm shape as its sibling commit",
                     "move the lambda's choice into the catalogue's pure plan as well")
        self.assertEqual(self.st.item("rework", "rw-other1234567")["state"], "open")
        self.tick(after=A.REWORK_ACK_MAX + 1)
        self.assertEqual(self.st.item("rework", "rw-other1234567")["state"], "fixing", "nobody re-landed it: a fixer")
        self.assertEqual(len(self.conditions("EXCEPTION_REWORK")), 2)

    def test_a_dropped_rework_closes_with_the_owner_told_why(self):
        self.land_e2c8()
        self.tick()
        rid = self.st.items("exception-review")[0]["id"]
        self.verdict(rid, "e2c8", "REWORK", "each arm holds a lambda that decides the client's detail read",
                     "lift the per-site choice into a pure plan and keep the arms as constructors")
        code, msg = A.rework_ack(self.st, "rw-e2c8", "drop", "the lambda is the client's constructor argument", "sub-1", self.t[0])
        self.assertEqual((code, self.st.item("rework", "rw-e2c8da09aa11")["state"]), (0, "acked"))
        self.assertTrue(any("dropped by sub-1: the lambda" in e["verdict"] for e in self.owner_notices()))
        self.assertEqual(A.rework_ack(self.st, "rw-e2c8", "drop", "", "x", self.t[0])[0], 1, "closed already")


if __name__ == "__main__":
    unittest.main()
