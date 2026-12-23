"""The pure decisions split out of mixed functions (ac-mixed-5, 2026-12-23): each runs on plain values, no fake."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402


class AlertsPureTest(unittest.TestCase):
    def test_alert_items_is_the_open_items_or_none_at_all(self):
        self.assertEqual(A.alert_items({"items": {"red:x": "e1"}}), {"red:x": "e1"})
        self.assertEqual(A.alert_items({}), {})
        self.assertEqual(A.alert_items({"items": None}), {})

    def test_alert_path_names_the_entry_file(self):
        self.assertEqual(A.alert_path("/inbox", "e1"), "/inbox/e1.json")


class GovfitsPureTest(unittest.TestCase):
    def test_suites_capped_refuses_at_the_cap_and_counts_only_suites(self):
        tickets = [{"class": "suite"}, {"class": "red"}, {"class": "suite"}]
        self.assertEqual(A.suites_capped(tickets, 2), (False, "2/2 agentctl suite run(s) going (the suite cap)", False))
        self.assertIsNone(A.suites_capped(tickets, 3))
        self.assertIsNone(A.suites_capped([], 1))

    def test_memory_short_waits_when_the_room_is_under_the_need(self):
        # 10 free - 4 reserve - 2 ramping = 4 GB of room; the work needs min(6, 5) = 5
        self.assertEqual(A.memory_short(10.0, 2.0, 6.0, 4.0, 5.0),
                         (False, "10.0 GB free, 2 GB still growing: 4.0 GB for the 5 GB it needs now", True))
        self.assertIsNone(A.memory_short(10.0, 2.0, 3.0, 4.0, 5.0))  # needs only 3
        self.assertEqual(A.memory_short(1.0, 0.0, 6.0, 4.0, 5.0)[1], "1.0 GB free, 0 GB still growing: 0.0 GB for the 5 GB it needs now")

    def cap(self, **kw):
        base = {"state": "ok", "cores": 10, "busy": 4.0, "charged": 4.0, "measured": 3.0, "queues": None}
        return {**base, **kw}

    def test_cpu_refusal_pauses_while_starved_on_the_run_queue(self):
        got = A.cpu_refusal(self.cap(state="starved", queues=(200.0, 200.0)), 2, 1.0, 0.5, 1.2)
        self.assertEqual(got[0], False)
        self.assertTrue(got[1].startswith("starved: run queue 200 (5-min 200) on 10 cores"))

    def test_cpu_refusal_pauses_while_starved_on_the_busy_cores(self):
        got = A.cpu_refusal(self.cap(state="starved", queues=(1.0, 1.0)), 2, 1.5, 0.75, 1.2)
        self.assertEqual(got, (False, "starved: 4.0 of 10 cores busy (pauses over 1.5x, resumes under 0.75x)", False))

    def test_cpu_refusal_holds_work_over_the_load_factor_only_when_something_is_charged(self):
        got = A.cpu_refusal(self.cap(), 9, 1.0, 0.5, 1.2)  # 4 + 9 > 12
        self.assertEqual(got, (False, "cores: 4 charged (3.0 measured, 4.0 busy) + 9 over 12 (1.2x 10 cores)", False))
        self.assertIsNone(A.cpu_refusal(self.cap(), 8, 1.0, 0.5, 1.2))  # 4 + 8 = 12
        self.assertIsNone(A.cpu_refusal(self.cap(charged=0.0), 99, 1.0, 0.5, 1.2))  # nothing charged: the head goes
        self.assertIsNone(A.cpu_refusal(self.cap(), 0, 1.0, 0.5, 1.2))  # asks no cores


class TreeReviewPureTest(unittest.TestCase):
    def test_flag_reason_orders_locked_protected_cache_missing(self):
        self.assertEqual(A.flag_reason({"locked": ""}, "/w/a", "main", False, True), "locked")
        self.assertEqual(A.flag_reason({}, "/w/a", "main", False, True), "on main")
        self.assertIsNone(A.flag_reason({}, "/w/a", "topic", False, True))
        self.assertEqual(A.flag_reason({"prunable": ""}, "/w/a", None, False, True),
                         "directory missing (prunable; not touched)")
        self.assertEqual(A.flag_reason({}, "/w/a", None, False, False), "directory missing (prunable; not touched)")

    def test_flag_reason_skips_a_cache_tree_unless_asked(self):
        cache = A.CACHE_TREES + "measure"
        self.assertIn("tool cache tree", A.flag_reason({}, cache, None, False, True))
        self.assertIsNone(A.flag_reason({}, cache, None, True, True))

    def test_use_reason_names_a_busy_process_before_recent_activity(self):
        self.assertEqual(A.use_reason([4, 5, 6, 7], 99.0, 100.0, 1.0), "in use by pid [4, 5, 6]")
        self.assertEqual(A.use_reason([], 100.0 - 600, 100.0, 1.0), "active 10 min ago")
        self.assertIsNone(A.use_reason([], 100.0 - 7200, 100.0, 1.0))
        self.assertIsNone(A.use_reason([], None, 100.0, 1.0))


class OrphanworkPureTest(unittest.TestCase):
    def test_between_turns_reads_in_turn_or_falls_back_to_a_recorded_session(self):
        self.assertTrue(A.between_turns({"in_turn": False}))
        self.assertFalse(A.between_turns({"in_turn": True}))
        self.assertFalse(A.between_turns({"bg_id": "s1"}))  # an older record: a recorded session is a turn
        self.assertTrue(A.between_turns({}))


class RedreposPureTest(unittest.TestCase):
    def fam(self, **kw):
        import re
        jobs = kw.pop("jobs", [])
        return {"name": "f", "_jobs": [re.compile(j) for j in jobs], **kw}

    def test_family_match_by_workflow_or_job_needs_the_kind_to_hold(self):
        M = A.FamilyMatch
        self.assertIs(A.family_match(self.fam(workflows=["Main"]), {"workflow": "Main"}, []), M.YES)
        self.assertIs(A.family_match(self.fam(jobs=["^unit"]), {"workflow": "X"}, ["unit-a"]), M.YES)
        self.assertIs(A.family_match(self.fam(workflows=["Main"]), {"workflow": "Other"}, []), M.NO)
        self.assertIs(A.family_match(self.fam(workflows=["Main"], kinds=["red"]), {"workflow": "Main", "kind": "x"}, []), M.NO)
        self.assertIs(A.family_match(self.fam(workflows=["Main"], kinds=["red"]), {"workflow": "Main", "kind": "red"}, []), M.YES)

    def test_family_match_by_kinds_alone(self):
        M = A.FamilyMatch
        self.assertIs(A.family_match(self.fam(kinds=["red"]), {"kind": "red"}, []), M.YES)
        self.assertIs(A.family_match(self.fam(kinds=["red"]), {"kind": "x"}, []), M.NO)
        self.assertIs(A.family_match(self.fam(), {"kind": "red"}, []), M.NO)

    def test_family_match_waits_on_the_gate_only_when_nothing_else_names_the_red(self):
        M = A.FamilyMatch
        self.assertIs(A.family_match(self.fam(outside_gate=True), {"workflow": "W"}, []), M.IF_OUTSIDE_GATE)
        self.assertIs(A.family_match(self.fam(outside_gate=True, workflows=["W"]), {"workflow": "W"}, []), M.YES)
        self.assertIs(A.family_match(self.fam(outside_gate=True, kinds=["red"]), {"workflow": "W", "kind": "x"}, []), M.NO)


if __name__ == "__main__":
    unittest.main()
