"""SILENCE A RED FOR 2 H WHILE IT IS FIXED (the owner, 2026-12-05: "add functionality to silence something for 2h while
it's fixed"). A known red -- Verify scrape recording's, from replays of an old broken recording -- kept reaching the
owner (the owner-decisions hook, the owner inbox, reminders) while its fix was underway. `agentctl silence KEY` mutes
it for the owner for a bounded time: notification only. The red gate, landing and Fixes-Red never read it."""
import argparse, contextlib, io, os, re, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from test_owner_only import OwnerOnlyBase  # noqa: E402
from harness import case_context  # noqa: E402
from fake_probes import registry  # noqa: E402

VAULT = "BLOCKED ON OWNER: ! secrets unlock bitcashier"
LIB = os.path.join(os.path.dirname(HERE), "lib", "agentctl")


class SilenceBase(OwnerOnlyBase):
    """A red waiting on the owner (told, in the snapshot's asks) and the commands, run on the test's clock."""

    def setUp(self):
        super().setUp()
        self.clock = type("TestClock", (A.Clock,), {"time": lambda _s: self.t[0]})()
        self.it = self.asked()

    def asked(self):
        it, _acts = self.launch(self.core_red(), outcome=VAULT)
        A.red_owner_reminders(self.st, self.t[0])
        return it

    def key(self):
        return self.it["data"]["key"]

    def _silence(self, secs=None):
        args = argparse.Namespace(key=self.key(), silence_for=secs, reason="its fix is underway")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = A.cmd_silence(args, self.st, self.clock, by="tester")
        return code, out.getvalue()

    def unsilence(self):
        args = argparse.Namespace(key=self.key())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = A.cmd_unsilence(args, self.st, self.clock, by="tester")
        return code, out.getvalue()

    def run_ticks(self, secs):
        """The clock moved `secs` in block-probe steps, the owner's block renewed as the tick does (its probe still failing)."""
        end = self.t[0] + secs
        while self.t[0] < end:
            self.t[0] = min(end, self.t[0] + A.BLOCK_PROBE_EVERY + 1)
            self.tick_blocks_now()

    def tick_blocks_now(self):
        A.red_renew_blocks(self.st, self.t[0], registry(A), inbox=case_context().inbox)

    def silences_listed(self):
        return A.silence_lines(self.st, self.t[0])

    def asks(self):
        """The asks the tick's snapshot carries at the test's time (write_snapshot reads the wall: its pieces are called here)."""
        return A.owner_asks(self.st, self.t[0])


class SilencedDecisionTest(SilenceBase):
    def test_a_silenced_decision_is_not_injected_into_the_owners_prompt_and_is_not_reminded(self):
        self.assertEqual(len(self.asks()), 1, "told before the silence")
        code, _out = self._silence(None)
        self.assertEqual(code, 0)
        self.assertEqual(self.asks(), [], "the owner-decisions hook reads the snapshot's asks: nothing to inject")
        before = len(self.owner_events())
        self.t[0] += 3 * 3600 // 2  # 90 min: past every reminder interval, inside the silence
        A.red_owner_reminders(self.st, self.t[0])
        self.assertEqual(len(self.owner_events()), before, "no reminder while silenced")

    def test_a_silenced_red_is_not_in_the_owner_inbox_and_an_entry_already_there_is_not_waited_on(self):
        ev = next(e for e in self.owner_events() if "WAITING ON YOU" in e["refs"]["verdict"])
        self.project(ev)
        self.assertEqual(len(self.unread_owner()), 1)
        want = A.wanted_kinds(None)
        self.assertEqual(len(A.unread_hits(want, True, {"owner"}, A.epoch_now(), frozenset(), A.inbox_entries())), 1)
        self._silence(None)
        silenced = A.silenced_items(self.st, self.t[0])
        self.assertEqual(A.unread_hits(want, True, {"owner"}, A.epoch_now(), silenced, A.inbox_entries()), [], "`inbox wait --audience owner` skips it")
        # a new entry of the silenced red is routed to nobody
        later = {**ev, "seq": ev["seq"] + 1}
        self.project(later)
        self.assertEqual([e for e in A.inbox_entries() if e.get("audience") == "owner" and e["id"].endswith(f"ev{later['seq']}-red-ask")], [])

    def test_the_unread_owner_count_of_the_status_line_leaves_out_a_silenced_reds_entry(self):
        self.project(next(e for e in self.owner_events() if "WAITING ON YOU" in e["refs"]["verdict"]))
        args = argparse.Namespace(ids=[], unread=True, audience="owner", count=True, limit=0, ack=False, json=False, verbose=False)

        def count():
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                A.cmd_inbox(args, self.st)
            return out.getvalue().strip()
        self.assertEqual(count(), "1")
        self._silence(None)
        self.assertEqual(count(), "0")
        self.unsilence()
        self.assertEqual(count(), "1")

    def test_the_owner_surfaces_it_again_when_the_silence_expires(self):
        self._silence(3600)
        self.assertEqual(self.asks(), [])
        self.run_ticks(3599)
        self.assertEqual(self.asks(), [])
        self.run_ticks(2)
        self.assertEqual(len(self.asks()), 1, "expired: the next tick's snapshot carries the ask again")
        self.assertEqual(A.silenced_items(self.st, self.t[0]), frozenset())
        self.assertEqual(self.silences_listed(), ["silenced: none"])

    def test_an_expired_silence_for_a_red_that_cleared_surfaces_nothing(self):
        self._silence(3600)
        self.st.revoke(A.red_block_of(self.st.item("red", self.it["id"]), self.st)["name"], "LIFTED: cleared")
        self.t[0] += 3601
        self.assertEqual(self.asks(), [], "nothing waits on the owner any more: nothing to show")

    def test_unsilence_restores_it_at_once(self):
        self._silence(None)
        self.assertEqual(self.asks(), [])
        code, out = self.unsilence()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.asks()), 1, "the very next snapshot, with no clock moving")
        self.assertEqual(self.unsilence()[0], 1, "unsilencing what is not silenced says so")

class SilencedStatusTest(SilenceBase):
    def test_a_silenced_red_stays_in_status_marked_with_who_until_when_and_why(self):
        self._silence(None)
        until = A.local_hhmm(self.t[0] + 2 * 3600)
        rows = A.status_reds(self.st, self.t[0])
        self.assertEqual([r["silenced"] for r in rows], [f"silenced until {until} by tester: its fix is underway"])
        text = A.render_red_status({"reds": rows, "dispatcher": {"alive": 0, "cap": 1}}, verbose=False)
        self.assertIn(self.key(), text)
        self.assertIn(f"silenced until {until} by tester: its fix is underway", text)
        items = {"change": [], "batch": [], "condition": [], "revert": [], "red": self.st.items("red")}
        snap = A.tick_snapshot([], items, [], None, self.t[0], "v", None, A.silenced_keys(self.st, self.t[0]))
        brief = snap["reds"][0]
        self.assertIn("silenced until", brief["silenced"])
        self.assertIn("silenced until", A.item_line(brief, self.t[0]))

    def test_an_unsilenced_red_carries_no_mark(self):
        self.assertEqual([r["silenced"] for r in A.status_reds(self.st, self.t[0])], [None])


class SilenceNeverTouchesTheGateTest(SilenceBase):
    def test_silencing_changes_no_red_item_and_no_gate_reading(self):
        flows = A.red_open_flows(self.core_repo(), self.st)
        reds = [(i["id"], i["state"], i["version"], i["deadline"], i["level"], i["data"]) for i in self.st.items("red")]
        active = set(A.red_active(self.st))
        rows = [{k: v for k, v in r.items() if k != "silenced"} for r in A.status_reds(self.st, self.t[0])]
        self._silence(None)
        self.assertEqual([(i["id"], i["state"], i["version"], i["deadline"], i["level"], i["data"])
                          for i in self.st.items("red")], reds, "the red items are byte for byte what they were")
        self.assertEqual(set(A.red_active(self.st)), active, "still an open red")
        self.assertEqual(A.red_open_flows(self.core_repo(), self.st), flows)
        self.assertEqual([{k: v for k, v in r.items() if k != "silenced"} for r in A.status_reds(self.st, self.t[0])], rows)

    def test_no_gate_landing_or_refusal_module_reads_a_silence(self):
        """THE STRUCTURAL PROOF: only the owner's notification paths (and the command) import silenceread.py."""
        importers = set()
        for name in os.listdir(LIB):
            if name.endswith(".py") and name != "silence.py":
                with open(os.path.join(LIB, name)) as source:
                    if re.search(r"^from agentctl\.silenceread import", source.read(), re.M):
                        importers.add(name[:-3])
        self.assertEqual(importers, {"ask", "alertroute", "inboxcli", "tickstate", "statusreds", "cliops", "gateline"}, "a new reader of the silences must be a NOTIFICATION path; "
                                                           "say so here, never the gate, landing, Fixes-Red or a refusal")

    def core_repo(self):
        return "bitcashier/core"


class SilenceLimitsTest(SilenceBase):
    def test_a_duration_over_the_cap_is_refused_and_silences_nothing(self):
        code, out = self._silence(A.SILENCE_MAX + 60)
        self.assertEqual(code, 2)
        self.assertIn("at most 4 h", out)
        self.assertEqual(self.silences_listed(), ["silenced: none"])
        self.assertEqual(self._silence(A.SILENCE_MAX)[0], 0, "the cap itself is allowed")

    def test_a_reason_is_required_and_the_red_must_be_open(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(A.cmd_silence(argparse.Namespace(key=self.key(), silence_for=None, reason=" "), self.st, self.clock), 2)
            self.assertEqual(A.cmd_silence(argparse.Namespace(key="nosuchred", silence_for=None, reason="x"), self.st, self.clock), 2)
        self.assertIn("--reason is required", out.getvalue())
        self.assertIn("has the key nosuchred", out.getvalue())

    def test_silencing_again_replaces_the_silence_and_each_move_is_an_event(self):
        self._silence(1800)
        self._silence(3600)
        self.assertEqual(len(A.silenced_keys(self.st, self.t[0])), 1)
        self.unsilence()
        kinds = [(e["kind"], e["text"]) for e in self.st.events(after=0, limit=5000) if e["item_type"] == "silence"]
        self.assertEqual([k for k, _t in kinds], ["silence.silenced", "silence.lifted", "silence.silenced", "silence.lifted"])
        self.assertIn("replaced by tester", kinds[1][1])
        self.assertIn("unsilenced by tester", kinds[3][1])
        item = self.st.items("silence")[0]["data"]
        self.assertEqual((item["by"], item["why"], item["key"]), ("tester", "its fix is underway", self.key()))

    def test_the_list_names_each_silence_with_its_end_who_and_why(self):
        self._silence(None)
        line = self.silences_listed()[0]
        self.assertIn(self.key(), line)
        self.assertIn("by tester: its fix is underway", line)


class SilencedConditionTest(SilenceBase):
    """2026-12-06 (the owner): an ESCALATED invariant (fseventsd CPU) could not be silenced: `silence` took reds and
    scheduled-workflow items only. An open recovery or invariant condition now takes it too, notification only."""
    KEY = "invariant-WP.27"

    def setUp(self):
        super().setUp()
        text = "INVARIANT WP.27: fseventsd uses 140% CPU"
        self.cond = self.st.put_item("condition", self.KEY, "open", {"key": self.KEY, "kind": "INVARIANT",
                                                                     "opened_at": self.t[0], "text": text})
        self.st.transition("condition", self.KEY, "open", self.cond["version"], level=1, event={
            "severity": "escalate", "text": text, "refs": {"verdict": text, "key": self.KEY, "command": "recover"}})

    def silence_key(self, key, secs=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = A.cmd_silence(argparse.Namespace(key=key, silence_for=secs, reason="the owner's fix is underway"),
                                 self.st, self.clock, by="tester")
        return code, out.getvalue()

    def told_to_the_owner(self):
        return [e for e in A.escalated_now(self.st) if e[0] == "condition"]

    def test_an_escalated_invariant_is_silenced_and_unsilenced_with_the_default_and_the_cap(self):
        self.assertEqual(len(self.told_to_the_owner()), 1, "escalated to the owner before the silence")
        code, out = self.silence_key(self.KEY)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.told_to_the_owner(), [], "no longer escalated to the owner")
        self.assertEqual(A.silenced_keys(self.st, self.t[0])[self.KEY]["until"], self.t[0] + A.SILENCE_DEFAULT)
        self.assertIn(f"condition:{self.KEY}", A.silenced_items(self.st, self.t[0]))
        self.assertIn("condition:invariant-WP", A.silenced_items(self.st, self.t[0]), "its inbox entries name the invariant")
        brief = A.tick_snapshot([], {"change": [], "batch": [], "red": [], "revert": [], "condition": self.st.items("condition")},
                                [], None, self.t[0], "v", None, A.silenced_keys(self.st, self.t[0]))["conditions"]
        self.assertIn("silenced until", brief[0]["silenced"])
        self.assertEqual(self.silence_key(self.KEY, A.SILENCE_MAX + 60)[0], 2, "the 4 h cap holds for a condition too")
        args = argparse.Namespace(key=self.KEY)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(A.cmd_unsilence(args, self.st, self.clock, by="tester"), 0)
        self.assertEqual(len(self.told_to_the_owner()), 1, "told again at once")

    def test_the_notifier_does_not_route_a_silenced_conditions_escalation_to_the_owner(self):
        ev = [e for e in self.st.item_events("condition", self.KEY) if e["severity"] == "escalate"][-1]
        it = self.st.item("condition", self.KEY)
        self.assertEqual(A.event_audience(self.st, ev, it, self.t[0]), "owner")
        self.silence_key(self.KEY)
        self.assertEqual(A.event_audience(self.st, ev, it, self.t[0]), "info")

    def test_silencing_a_condition_changes_no_condition_item(self):
        before = [(i["id"], i["state"], i["version"], i["deadline"], i["level"], i["data"]) for i in self.st.items("condition")]
        self.silence_key(self.KEY)
        self.assertEqual([(i["id"], i["state"], i["version"], i["deadline"], i["level"], i["data"])
                          for i in self.st.items("condition")], before)

    def test_an_unknown_or_closed_condition_key_is_still_refused(self):
        code, out = self.silence_key("invariant-NOPE.1")
        self.assertEqual(code, 2)
        self.assertIn("has the key invariant-NOPE.1", out)
        self.st.transition("condition", self.KEY, "closed", self.st.item("condition", self.KEY)["version"],
                           event={"cause": "probe", "text": "closed"})
        self.assertEqual(self.silence_key(self.KEY)[0], 2, "a closed condition is nothing to silence")


if __name__ == "__main__":
    unittest.main()
