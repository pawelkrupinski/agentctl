"""One agentctl editor (Agent B item 4): `agentctl issue` files a defect in the store and on the status page, the
red fixer is told to use it, and ~/bin's pre-commit hook refuses a fixer's commit."""
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A, Base, TOOL  # noqa: E402
from status_helpers import deadline_walk  # noqa: E402
from harness import case_context  # noqa: E402
from fake_probes import registry  # noqa: E402
from fake_clock import on_clock  # noqa: E402
from test_alerts import AlertBase  # noqa: E402

HOOK = os.path.join(HERE, "..", "hooks", "pre-commit")
FIXER_ENV = ("CLAUDE_CODE_SESSION_ID", "AGENTCTL_RED_FIXER", "AGENTCTL_FIXER_RECORD", "AGENTCTL_AGENT_NAME")


class NoFixerBase(Base):
    def setUp(self):
        super().setUp()
        self.saved_env = {k: os.environ.pop(k, None) for k in FIXER_ENV}

    def tearDown(self):
        for k, v in self.saved_env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        super().tearDown()


class IssueTest(NoFixerBase):
    def test_closing_an_unknown_issue_says_so_and_fails(self):
        rc, out = self.run_tool("issue", "--close", "no-such-issue")
        self.assertEqual(rc, 1, out)
        self.assertIn("issue no-such-issue: no such issue", out)

    def test_an_issue_is_stored_listed_on_the_status_page_and_closed(self):
        rc, out = self.run_tool("issue", "land drops the --stash flag", cwd=self.r.path)
        self.assertEqual(rc, 0, out)
        self.assertIn("ISSUE ", out)
        [it] = A.process_store(A.epoch_now).items("issue")
        self.assertEqual((it["state"], it["data"]["text"]), ("open", "land drops the --stash flag"))
        self.assertEqual(os.path.realpath(it["data"]["cwd"]), os.path.realpath(self.r.path))
        data = A.status_data(memos=case_context().caches.status, machine=A.machine_probe(A.knob_machine()), store=A.process_store(A.epoch_now), now_=A.epoch_now(), bound=10, clock=case_context().clock)
        self.assertEqual([i["text"] for i in data["issues"]], ["land drops the --stash flag"])
        self.assertIn('sec("agentctl issues"', A.STATUS_PAGE_HTML)
        rc, out = self.run_tool("issue", "--list")
        self.assertIn("land drops the --stash flag", out)
        rc, out = self.run_tool("issue", "--close", it["id"], "--note", "fixed in abc")
        self.assertEqual(rc, 0, out)
        self.assertEqual(A.process_store(A.epoch_now).item("issue", it["id"])["state"], "closed")
        self.assertEqual(A.status_data(memos=case_context().caches.status, machine=A.machine_probe(A.knob_machine()), store=A.process_store(A.epoch_now), now_=A.epoch_now(), bound=10, clock=case_context().clock)["issues"], [])
        rc, out = self.run_tool("issue", "--list")
        self.assertIn("no open agentctl issues", out)

    def test_an_open_issue_escalates_weekly_never_times_out_silently(self):
        self.assertEqual(deadline_walk("issue", "open"), (False, True))

    def test_a_store_without_the_issue_machine_says_not_filed(self):
        saved = A.MACHINES.pop("issue")
        try:
            rc, out = self.run_tool("issue", "x")
        finally:
            A.MACHINES["issue"] = saved
        self.assertEqual(rc, 2)
        self.assertIn("NOT FILED", out)


class AmFixerTest(NoFixerBase):
    def am(self, **env):
        e = {k: v for k, v in os.environ.items() if k not in FIXER_ENV}
        e.update(env)
        return subprocess.run([sys.executable, TOOL, "red", "am-fixer"], capture_output=True, text=True, env=e,
                              timeout=60)

    def test_anybody_but_a_fixer_is_not_one(self):
        self.assertEqual(self.am().returncode, 1)
        self.assertEqual(self.am(CLAUDE_CODE_SESSION_ID="s-1").returncode, 1)
        # a session never takes a fixer's identity from an inherited environment (74e2ec5)
        self.assertEqual(self.am(CLAUDE_CODE_SESSION_ID="s-1", AGENTCTL_RED_FIXER="1",
                                 AGENTCTL_AGENT_NAME="red-fixer-1").returncode, 1)

    def test_a_fixer_by_its_session_record_or_by_its_environment_without_a_session(self):
        rec = A.reds_dir("2400", "fixer.json")
        os.makedirs(os.path.dirname(rec), exist_ok=True)
        A.write_json(rec, {"run": 2400, "session": "s-2", "started": A.iso_at(A.epoch_now())})
        r = self.am(CLAUDE_CODE_SESSION_ID="s-2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("2400", r.stdout)
        self.assertEqual(self.am(AGENTCTL_RED_FIXER="1").returncode, 0)

    def test_a_fixer_of_agentctls_own_red_is_its_editor_not_a_fixer_to_refuse(self):
        """Issue 20261128T184031-1bad3a: red 364 (agentctl's tests.yml) was dispatched to a red fixer, red-repos.json
        telling it to push with selfpush, while ~/bin's pre-commit refused every commit of a red fixer: its fix sat
        uncommitted. A fixer of a red whose repo pushes with `selfpush` (agentctl's own) edits agentctl in its worktree:
        `am-fixer` answers 1 for it (the main checkout stays refused by the hook's own test)."""
        rec = A.reds_dir("agentctl-364", "fixer.json")
        os.makedirs(os.path.dirname(rec), exist_ok=True)
        A.write_json(rec, {"run": 364, "session": "s-3", "repo": "pawelkrupinski/agentctl", "started": A.iso_at(A.epoch_now())})
        r = self.am(CLAUDE_CODE_SESSION_ID="s-3")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("agentctl's own red", r.stderr)
        A.write_json(rec, {"run": 364, "session": "s-3", "repo": "pawelkrupinski/movies", "started": A.iso_at(A.epoch_now())})
        self.assertEqual(self.am(CLAUDE_CODE_SESSION_ID="s-3").returncode, 0, "a movies fixer is still refused")

    def test_the_dispatch_record_names_the_reds_repo(self):
        u = {"key": "k", "run": {"number": 364, "databaseId": 1}, "workflow": "tests", "repo": "pawelkrupinski/agentctl"}
        rec = A.dispatch_record(u, 364, "why", None, None, "high", "red/k", {"epoch": 1}, [], "/d", 0, "/wt", A.epoch_now())
        self.assertEqual(rec["repo"], "pawelkrupinski/agentctl")


class PreCommitHookTest(unittest.TestCase):
    def setUp(self):
        # commits are made in a linked worktree: the hook refuses any commit in the main checkout
        main = tempfile.mkdtemp()
        self.repo = os.path.join(main, "wt")
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t"}
        for args in (["init", "-q", main], ["-C", main, "commit", "-q", "--allow-empty", "-m", "base"],
                     ["-C", main, "worktree", "add", "-q", "-b", "x", self.repo],
                     ["-C", main, "config", "core.hooksPath", os.path.dirname(os.path.abspath(HOOK))]):
            subprocess.run(["git", *args], check=True, env=env)

    def commit(self, tool, **env):
        e = {k: v for k, v in os.environ.items() if k not in FIXER_ENV}
        e.update(env, AGENTCTL_HOOK_TOOL=tool)
        return subprocess.run(["git", "-C", self.repo, "commit", "-q", "--allow-empty", "-m", "x"], capture_output=True,
                              text=True, env=e, timeout=60)

    def fake_tool(self, rc):
        p = os.path.join(self.repo, f"tool-{rc}")
        with open(p, "w") as f:
            f.write(f"#!/bin/sh\necho red-fixer-9\nexit {rc}\n")
        os.chmod(p, 0o755)
        return p

    def test_a_fixer_is_refused_and_told_to_file_an_issue(self):
        r = self.commit(TOOL, AGENTCTL_RED_FIXER="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("agentctl issue", r.stderr)

    def test_anybody_else_commits(self):
        self.assertEqual(self.commit(TOOL).returncode, 0)

    def test_a_broken_agentctl_never_blocks_the_commit_that_fixes_it(self):
        r = self.commit(self.fake_tool(3))
        self.assertEqual(r.returncode, 0)
        self.assertIn("could not tell", r.stderr)
        self.assertEqual(self.commit(self.fake_tool(0)).returncode, 1)


class IssueEscalationTest(AlertBase):
    """The owner, 2026-11-11 (issue 20261111T143441-75a957): an open issue past its week escalates with ONE
    NOTIFICATION PER ISSUE, re-armed weekly while open. Before tick_issues nothing ever moved an issue (69 overdue,
    all level 0, AgentctlItemsPastDeadline firing)."""
    WEEK = 7 * 86400

    def setUp(self):
        super().setUp()
        self.t = [1_000_000.0]
        self.st = A.Store(path=os.path.join(self.root, "clocked.db"), clock=lambda: self.t[0])
        self.ids = [A.issue_open(self.st, f"defect {n}", f"agent-{n}", self.t[0] + n)["id"] for n in range(3)]
        A.issue_close(self.st, A.issue_open(self.st, "fixed already", "agent-x", A.epoch_now())["id"], "fixed in abc", "maintainer")

    def tick_all(self, passes=5):
        """Ticks and notifier passes, the gap apart, until every due issue is told; returns the ticks' reports."""
        did = []
        for _ in range(passes):
            did += A.tick_issues(self.st)
            A.notify_escalations(self.st, runs=case_context().runs)
            self.t[0] += A.ISSUE_ESCALATE_GAP
        return did

    def escalations(self):
        return [e for e in self.st.events(limit=5000) if e["item_type"] == "issue" and e["severity"] == "escalate"]

    def test_nothing_escalates_before_its_week(self):
        self.t[0] += self.WEEK - 3600  # five passes, the gap apart, stay inside the week
        self.assertEqual(self.tick_all(), [])
        self.assertEqual(self.shown(), [])

    def test_each_overdue_issue_is_one_notification_naming_it_its_filer_and_text(self):
        self.t[0] += self.WEEK + 10
        did = self.tick_all()
        self.assertEqual(len(did), 3, did)
        shown = self.shown()
        self.assertEqual(len(shown), 3, shown)  # one each, never a digest
        for n, iid in enumerate(self.ids):
            [line] = [s for s in shown if iid in s]
            self.assertIn(f"agent-{n}", line)
            self.assertIn(f"defect {n}", line)
            it = self.st.item("issue", iid)
            self.assertEqual((it["state"], it["level"]), ("open", 1))
            self.assertAlmostEqual(it["deadline"] - self.t[0], self.WEEK, delta=10 * A.ISSUE_ESCALATE_GAP)
        self.assertEqual(len(self.escalations()), 3, "the closed issue never escalates")

    def test_repeated_ticks_never_notify_twice_and_the_next_week_notifies_each_again(self):
        self.t[0] += self.WEEK + 10
        self.tick_all()
        self.tick_all(passes=20)  # a day of ticks inside the week: nothing new
        self.assertEqual((len(self.escalations()), len(self.shown())), (3, 3))
        self.t[0] += self.WEEK
        self.tick_all()
        self.assertEqual((len(self.escalations()), len(self.shown())), (6, 6))
        self.assertEqual({self.st.item("issue", i)["level"] for i in self.ids}, {2})

    def test_a_closed_issue_stops_escalating(self):
        self.t[0] += self.WEEK + 10
        self.tick_all()
        A.issue_close(self.st, self.ids[0], "fixed in def", "maintainer")
        self.t[0] += self.WEEK
        self.tick_all()
        self.assertEqual(len([e for e in self.escalations() if e["item_id"] == self.ids[0]]), 1)
        self.assertEqual(self.st.item("issue", self.ids[0])["state"], "closed")

    def test_the_server_tick_runs_it(self):
        self.assertIn("issues", [n for n, _ in A.server_steps("/r", self.root, lambda f: f, *on_clock(A.Clock()), registry(A), batch_said=case_context().caches.batch_said, behind_said=case_context().caches.behind_said,
                blocker=case_context().caches.status.blocker, bounded=case_context().caches.bounded,
                detached=case_context().runner.detached, flow_bounds=case_context().caches.flow_bounds,
                identity_known=case_context().caches.identity_known, inbox=case_context().inbox,
                kept_known=case_context().caches.kept_known, lander_landed_at=case_context().caches.lander_landed_at,
                landed_looked=case_context().caches.landed_looked, link_reads=case_context().caches.link_reads,
                machine=case_context().machine, main_fetched=case_context().caches.main_fetched,
                missing_row_said=case_context().caches.missing_row_said,
                never_green_at=case_context().caches.never_green_at, others_said=case_context().caches.others_said,
                overlap_known=case_context().caches.overlap_known, policy_said=case_context().caches.policy_said,
                production=case_context().caches.production, ran_at=case_context().caches.ran_at,
                retired=case_context().caches.retired, runs=case_context().runs,
                tick_facts=case_context().caches.tick_facts, trailer_fixes=case_context().caches.trailer_fixes,
                zombies_seen=case_context().caches.zombies_seen, sleeps=case_context().sleeps, looks=case_context().caches.main_looks, leases=case_context().leases)])


if __name__ == "__main__":
    unittest.main()
