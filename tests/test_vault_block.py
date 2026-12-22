"""A VAULT ASK IS ONE OWNER ITEM PER VAULT (2026-11-16, Order independence #77 [ios]). Its fixer's fix waited on commit
signing while the `movies` vault was locked; it ended BLOCKED ON OWNER five turns in four minutes, then sat as an owner
decision until the owner hand-ran `agentctl decide` at 05:01Z. Now such a red waits on ONE lease per vault
(block/cause/vault-<ns>): the owner is told once for every red it holds, with the one line that resumes them all,
`agentctl decide vault-<ns> here`. No unlock resumes them by itself (review round 3): an unlock is pinned to ONE session
anchor and signing asks Touch ID per anchor, so the owner's unlock in his own session never lets a fixer sign; the
resumed fixer probes its own signing first, while the owner is at the machine."""
import argparse, contextlib, io, json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from fake_probes import registry  # noqa: E402
from test_owner_ask import AskBase  # noqa: E402

DIAG = ("DIAGNOSED: the first app launch on CI's freshly booted simulator times out; the fix is in stash e94585c437a9 "
        "but its proof can't run: `secrets run movies TMDB_API_KEY -- scripts/ios-local-server` failed (locked); "
        "decide: run `! secrets unlock movies`, so the fix can be proved, committed with `Fixes-Red: 77` and landed")
BLOCKED = ("BLOCKED ON OWNER: `! secrets unlock movies`: `secrets run movies TMDB_API_KEY -- sbt itAll` failed while "
           "the vault is locked")


class VaultBase(AskBase):
    def setUp(self):
        super().setUp()

    def ios_red(self, key="oi77", n=77):
        return self.red(key=key, workflow="Order independence", job="ios", kind="test",
                        last_run={"number": n, "databaseId": 9000 + n})

    def tick_blocks(self):
        self.t[0] += A.BLOCK_PROBE_EVERY + 1
        return A.red_renew_blocks(self.st, self.t[0], registry(A), inbox=case_context().inbox)

    def step(self, it):
        return A.red_step(self.st, self.st.item("red", it["id"]), None, None, {}, None, "pawelkrupinski/movies",
                          self.t[0], clock=case_context().clock, inbox=case_context().inbox, link_reads=case_context().caches.link_reads,
                                  retired=case_context().caches.retired, runs=case_context().runs, sleeps=case_context().sleeps, looks=case_context().caches.main_looks)

    def owner_told(self):
        return [e for e in self.events() if "WAITING ON YOU" in str((e.get("refs") or {}).get("verdict"))]


class VaultAskTest(VaultBase):
    def test_the_decide_vault_line_itself_is_a_vault_ask(self):
        """2026-11-22, Order independence #105: turns 69-71 ended `BLOCKED ON OWNER: ~/bin/agentctl decide vault-movies
        "here"` -- the line the owner is told -- and, unread as a vault ask, each was re-offered ~2 min later."""
        it, _acts = self.launch(self.ios_red(), outcome='BLOCKED ON OWNER: ~/bin/agentctl decide vault-movies "here" '
                                                        '(`secrets run movies OMDB_API_KEY -- sbt it` failed: locked)')
        self.assertEqual(it["state"], "blocked-external")
        self.assertEqual(A.red_block_of(it, self.st)["name"], "block/cause/vault-movies")

    def test_a_vault_ask_reading_no_secret_in_an_unsigned_repo_goes_back_to_its_fixer(self):
        """2026-11-22, Tool self-tests #480 / Alert backtest #20: `BLOCKED ON OWNER: ! secrets unlock movies` after a
        land's push failed (DNS) and `env --check` said the vault was locked -- no movies secret in the fix. Released
        three times, each back on the vault within minutes. movies' main is unsigned: such an ask is no owner's."""
        for outcome in ("BLOCKED ON OWNER: ! secrets unlock movies",
                        "BLOCKED ON OWNER: secrets unlock movies: `agentctl env --check` says vault movies locked",
                        'BLOCKED ON OWNER: ~/bin/agentctl decide vault-movies "here"'):
            it, _acts = self.launch(self.ios_red(key=f"k{abs(hash(outcome)) % 9999}"), outcome=outcome)
            self.assertEqual(it["state"], "offered", outcome)
            self.assertIsNone(A.red_block_of(it, self.st), outcome)
            self.assertIn("no movies secret was read", it["data"]["diagnosis"])
            self.assertIn("secrets run movies <KEY>", it["data"]["diagnosis"])
        self.assertFalse(self.owner_told(), "nothing reaches the owner")

    def test_a_vault_ask_in_a_repo_that_signs_still_waits_on_the_vault(self):
        saved = A.repo_signs
        A.repo_signs = lambda o_r: True
        self.addCleanup(setattr, A, "repo_signs", saved)
        it, _acts = self.launch(self.ios_red(), outcome="BLOCKED ON OWNER: ! secrets unlock movies: signing refused")
        self.assertEqual(it["state"], "blocked-external")

    def test_a_diagnosed_vault_ask_waits_on_the_vault_lease_not_on_a_decision(self):
        it, _acts = self.launch(self.ios_red(), outcome=DIAG)
        self.assertEqual(it["state"], "blocked-external")
        blk = A.red_block_of(it, self.st)
        self.assertEqual(blk["name"], "block/cause/vault-movies")
        self.assertFalse(blk["meta"].get("decision"), "a vault ask is no per-red owner decision")
        self.assertIsNone(blk["meta"].get("probe"), "no unlock in another session resumes it by itself")
        ask = A.red_ask(it, blk)
        self.assertIn('decide vault-movies "here"', ask["how"])
        self.assertIn("WAITING ON YOU", self.view(it)[1])

    def test_a_vault_ask_on_a_red_whose_fix_is_pending_keeps_it_pending(self):
        """2026-11-22: five vault asks on reds whose fix had landed were REFUSED (`fix-pending -> blocked-external is no
        move of its machine`): red.illegal records, the ask lost. A pending fix waits on no vault."""
        it = self.st.put_item("red", "fp1", "fix-pending", {"key": "fp1", "workflow": "Main", "job": "test",
                                                          "last_run": {"number": 7}, "fix": {"sha": "abc"}})
        lines = A.red_vault_block(self.st, it, {}, "movies", "BLOCKED ON OWNER [vault]", self.t[0])
        it = self.st.item("red", "fp1")
        self.assertEqual(it["state"], "fix-pending", lines)
        self.assertEqual(it["data"].get("vault_ask"), "movies")
        self.assertFalse([e for e in self.st.item_events("red", "fp1") if e["kind"] == "red.illegal"])
        self.assertIsNone(self.st.get(A.block_lease(cause="vault-movies")), "no owner ask for a fix in flight")

    def test_a_blocked_on_owner_vault_verdict_waits_too_never_re_offered_every_turn(self):
        it, _acts = self.launch(self.ios_red(), outcome=BLOCKED)
        self.assertEqual(it["state"], "blocked-external", "#77 was offered back to its owner 4 times in 4 minutes")
        self.assertEqual(A.red_block_of(it, self.st)["name"], "block/cause/vault-movies")

    def test_it_stays_blocked_until_the_owner_says_he_is_at_the_machine(self):
        it, _acts = self.launch(self.ios_red(), outcome=DIAG)
        for _ in range(3):
            self.tick_blocks()
            self.step(it)
        it = self.st.item("red", it["id"])
        self.assertEqual(it["state"], "blocked-external")
        self.assertIsNotNone(A.red_block_of(it, self.st))

    def test_decide_vault_resumes_it_with_the_signing_probe_first_and_closes_its_alert(self):
        it, _acts = self.launch(self.ios_red(), outcome=DIAG)
        A.red_owner_reminders(self.st, self.t[0])
        told = self.owner_told()
        self.assertEqual(len(told), 1)
        line = told[0]["refs"]["verdict"]
        self.assertIn('decide vault-movies "here"', line, "the one line to run is in the telling")
        eid = A.alert_write({"id": "20261116T034801000000-ev1-red-ask", "at": self.t[0], "command": "red", "cwd": "/",
                             "final": True, "exit": 1, "verdict": line, "verdicts": [line], "tail": [],
                             "item_type": "red", "item_id": it["id"]}, A.CurrentStore(A.process_store, A.epoch_now))
        rc, out = A.red_decide(self.st, "pawelkrupinski/movies", "vault-movies", "here", runs=case_context().runs)
        self.assertEqual(rc, 0, out)
        self.assertIn("DECIDED", out[0])
        it = self.st.item("red", it["id"])
        self.assertEqual(it["state"], "offered", "re-offered to a fixer, as a decide does")
        self.assertIsNone(A.red_block_of(it, self.st))
        dec = it["data"]["decision"]
        self.assertEqual(dec["status"], "in-progress")
        self.assertIsNone(it["data"].get("ask"))
        u = {"workflow": "Order independence", "job": "ios", "kind": "test", "line": "",
             "run": {"number": 77, "databaseId": 9077}, "decision": dec}
        prompt = A.fixer_prompt(u, "/w", "the brief")
        # an unlock is pinned to ONE Claude Code session (secrets' session anchor), never the fixer's own: its first
        # use raises its own Touch ID prompt, probed first while the owner is there -- never by signing in movies,
        # whose fixers commit unsigned (fixer_env): the probe is the command that needed the vault
        self.assertNotIn("commit-tree -S", prompt)
        self.assertIn("run again the one command that needed the vault", prompt)
        # Alert backtest #20, 2026-11-22 15:52Z / 15:54Z: released twice, re-blocked within 3 min each time -- the
        # session took `agentctl env --check` for "the command that needed the vault", which only reads `secrets
        # status` and never raises a Touch ID prompt: no release could ever clear it
        self.assertIn("never `agentctl env --check`", prompt)
        self.assertIn("name the command that failed and its error", prompt)
        self.assertIn("BLOCKED ON OWNER: ! secrets unlock movies", dec["answer"])
        self.assertNotIn("WAITING ON YOU", self.view(it)[1])
        A.reconcile_alerts(self.st, force=True)
        self.assertTrue(A.alert_acked(A.inbox_dir(), eid), "the owner's WAITING ON YOU alert closes with the block")

    def test_decide_vault_with_nothing_waiting_on_it_says_so(self):
        rc, out = A.red_decide(self.st, "pawelkrupinski/movies", "vault-movies", "here", runs=case_context().runs)
        self.assertEqual(rc, 1)
        self.assertIn("no red waits on the movies vault", out[0])


class OneItemTest(VaultBase):
    def test_n_reds_on_the_locked_vault_tell_the_owner_once_and_resume_together(self):
        reds = [self.launch(self.ios_red(key=f"r{i}", n=70 + i), outcome=DIAG, minutes=1)[0] for i in range(3)]
        names = {A.red_block_of(r, self.st)["name"] for r in reds}
        self.assertEqual(names, {"block/cause/vault-movies"}, "ONE lease for the vault")
        A.red_owner_reminders(self.st, self.t[0])
        told = self.owner_told()
        self.assertEqual(len(told), 1, [e["refs"]["verdict"] for e in told])
        for n in (70, 71, 72):
            self.assertIn(f"Order independence #{n}", told[0]["refs"]["verdict"])
        late = self.launch(self.ios_red(key="a0", n=69), outcome=BLOCKED, minutes=1)[0]  # joins later, sorting first
        A.red_owner_reminders(self.st, self.t[0])
        self.assertEqual(len(self.owner_told()), 1, "a red joining the vault's wait is no second telling")
        rc, out = A.red_decide(self.st, "pawelkrupinski/movies", "vault-movies", "here", runs=case_context().runs)
        self.assertEqual((rc, len(out)), (0, 4), out)
        for r in reds + [late]:
            self.assertEqual(self.st.item("red", r["id"])["state"], "offered")


class VaultRetryTest(VaultBase):
    """Issue 20261122T155226-a54db9 (Alert backtest #20, Tool self-tests #482: three owner turns on 2026-11-22): after
    `decide vault-movies here` the resumed fixer ran again the command that needed the vault, and every `secrets get |
    run | status` read `locked` -- only a session's own `secrets unlock` raises Touch ID -- so it ended BLOCKED ON OWNER
    again, with nothing for the owner to answer. Now `agentctl vault-retry <red>` raises that one prompt (the owner's
    decision, 2026-11-30): once per decision, only for a red the owner's vault answer resumed, only in the foreground."""

    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.tmp.name, "secrets-bin")
        os.makedirs(self.bin)
        self.calls = os.path.join(self.tmp.name, "secrets.calls")
        p = os.path.join(self.bin, "secrets")
        with open(p, "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> {self.calls}\n'
                    'case "$1" in unlock) [ -n "$UNLOCK_REFUSED" ] && { echo "user cancelled" >&2; exit 1; } ;; '
                    'status) echo locked ;; esac\nexit 0\n')
        os.chmod(p, 0o755)
        for k in ("PATH", "AGENTCTL_INTERACTIVE", "UNLOCK_REFUSED", "AGENTCTL_DETACHED", "AGENTCTL_NO_SECRETS"):
            self.saved_env.setdefault(k, os.environ.get(k))
        os.environ["PATH"] = self.bin + ":" + os.environ["PATH"]
        os.environ["AGENTCTL_INTERACTIVE"] = "1"

    def unlocks(self):
        if not os.path.exists(self.calls):
            return []
        with open(self.calls) as f:
            return [l for l in f.read().splitlines() if l.startswith("unlock")]

    def retry(self, key="oi77"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = A.cmd_vault_retry(argparse.Namespace(red=key), self.st)
        return rc, out.getvalue()

    def decided(self, key="oi77"):
        it, _acts = self.launch(self.ios_red(key=key), outcome=DIAG)
        rc, out = A.red_decide(self.st, "pawelkrupinski/movies", "vault-movies", "here", runs=case_context().runs)
        self.assertEqual(rc, 0, out)
        return self.st.item("red", it["id"])

    def test_the_resumed_fixer_is_told_to_raise_its_one_prompt(self):
        it = self.decided()
        dec = it["data"]["decision"]
        self.assertEqual(dec.get("vault"), "movies")
        self.assertIn("~/bin/agentctl vault-retry oi77", dec["answer"])
        self.assertEqual(A.parser().parse_args(["vault-retry", "oi77"]).red, "oi77")

    def test_the_retry_raises_the_prompt_once_and_never_again(self):
        self.decided()
        rc, out = self.retry()
        self.assertEqual((rc, self.unlocks()), (0, ["unlock movies"]), out)
        self.assertIn("vault movies unlocked for this session", out)
        rc, out = self.retry()
        self.assertEqual(rc, 2)
        self.assertIn("already raised for this decision", out)
        self.assertEqual(self.unlocks(), ["unlock movies"], "one prompt per decide, never a loop")

    def test_a_refused_prompt_is_said_and_the_decision_stays_pending(self):
        it = self.decided()
        os.environ["UNLOCK_REFUSED"] = "1"
        rc, out = self.retry()
        self.assertEqual(rc, 1)
        self.assertIn("NOT UNLOCKED", out)
        self.assertIn("user cancelled", out)
        self.assertIn("BLOCKED ON OWNER: ! secrets unlock movies", out)
        self.assertEqual(self.st.item("red", it["id"])["data"]["decision"]["status"], "in-progress")
        self.assertEqual(self.retry()[0], 2, "no second prompt after a refusal")
        self.assertEqual(len(self.unlocks()), 1)

    def test_a_timed_out_prompt_is_said(self):
        rc, line = A.unlock_verdict("movies", 124, "")
        self.assertEqual(rc, 1)
        self.assertIn("not answered in 120 s", line)

    def test_no_prompt_without_the_owners_vault_decision(self):
        self.launch(self.ios_red(), outcome=DIAG)  # waits on the vault: the owner has not said he is at the machine
        rc, out = self.retry()
        self.assertEqual(rc, 2)
        self.assertIn("NO PROMPT", out)
        self.assertEqual(self.retry("nosuchred")[0], 2)
        self.assertEqual(self.unlocks(), [])

    def test_no_prompt_from_a_background_process(self):
        self.decided()
        os.environ.pop("AGENTCTL_INTERACTIVE")
        os.environ["AGENTCTL_DETACHED"] = "1"
        rc, out = self.retry()
        self.assertEqual(rc, 2)
        self.assertIn("not a foreground session", out)
        self.assertEqual(self.unlocks(), [])


if __name__ == "__main__":
    unittest.main()
