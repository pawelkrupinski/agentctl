"""A SCHEDULED WORKFLOW THAT NEVER WENT GREEN, OR WENT RED AND STAYED RED, IS ONE OWNER ITEM (the owner, 2026-12-05: Live
sites, added 11-25, failed every night for ten days unnoticed -- a red of a never-green workflow is untracked on purpose
(reduntracked.py), which left a scheduled one with nobody looking). scheduledhealth.py decides it from the snapshot's runs
(pure), opens one `scheduled_health` item and one NEVER GREEN / STAYED RED inbox entry, clears the item on the first green
run, and `agentctl silence scheduled:<file>` mutes it."""
import argparse, contextlib, io, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from test_red import run, MOVIES  # noqa: E402
from test_reds import RedsBase  # noqa: E402

NOW = A.iso_epoch("2026-12-05T12:00:00Z")
LIVE = {"Live sites": "live-sites.yml"}


def runs_of(*conclusions, first="2026-12-01"):
    """One workflow's runs, newest first; the oldest created on `first`, the others on the 4th."""
    n = len(conclusions)
    return [run(100 + i, n - i, "Live sites", "live-sites.yml", "sha", conclusion=c, status="completed" if c else "in_progress",
                created=f"{first}T21:12:00Z" if i == n - 1 else f"2026-12-04T{20 - i:02d}:00:00Z")
            for i, c in enumerate(conclusions)]


class ScheduledHealthBase(RedsBase):
    def setUp(self):
        super().setUp()
        self.verdicts = []

    def look(self, rows, ever_green=A.Answer.NO, flows=LIVE):
        """One pass over snapshot rows [(workflow, runs)] with the workflow's ever-green answer."""
        outside = None if rows is None else [{"name": n, "runs": r} for n, r in rows]
        return A.scheduled_health_pass(self.st, MOVIES, outside, flows, NOW, ever_green=lambda _n, _r: ever_green,
                                       verdict_of=lambda r: self.verdicts.append(r["number"]) or "test: LiveSitesSpec failed",
                                       inbox=case_context().inbox)

    def items(self, state="open"):
        return self.st.items("scheduled_health", [state])

    def entries(self):
        return [e for e in A.inbox_entries() if e.get("kind") in ("NEVER_GREEN", "STAYED_RED")]


class NeverGreenTest(ScheduledHealthBase):
    def test_a_never_green_scheduled_workflow_raises_one_owner_item_naming_its_run_count_first_run_and_verdict(self):
        acts = self.look([("Live sites", runs_of("failure", "failure", "failure"))])
        self.assertEqual(acts, ["opened Live sites: never-green"])
        (item,) = self.items()
        self.assertEqual((item["data"]["key"], item["data"]["kind"], item["data"]["runs"]), ("scheduled:live-sites.yml", "never-green", 3))
        (entry,) = self.entries()
        self.assertEqual(entry["audience"], "owner")
        for said in ("NEVER GREEN", "Live sites", "live-sites.yml", "3 decided run(s) since 2026-12-01", "#3: test: LiveSitesSpec failed",
                     "agentctl ci-why 100"):
            self.assertIn(said, entry["verdict"])
        self.look([("Live sites", runs_of("failure", "failure", "failure", "failure"))])
        self.assertEqual((len(self.items()), len(self.entries()), self.verdicts), (1, 1, [3]), "one item per workflow, told once")

    def test_two_failures_of_a_young_workflow_are_not_yet_never_green_but_an_old_first_run_is(self):
        self.assertEqual(self.look([("Live sites", runs_of("failure", "failure", first="2026-12-04"))]), [])
        self.assertEqual(self.look([("Live sites", runs_of("failure", "failure", first="2026-12-01"))]), ["opened Live sites: never-green"],
                         "its first run is over three days old")

    def test_cancelled_and_skipped_runs_are_ignored(self):
        self.assertEqual(self.look([("Live sites", runs_of("failure", "cancelled", "cancelled", "skipped", "failure", first="2026-12-04"))]), [],
                         "two decided runs, young: the three that decided nothing do not count")
        self.look([("Live sites", runs_of("failure", "cancelled", "failure", "cancelled", "failure", first="2026-12-04"))])
        self.assertEqual(self.items()[0]["data"]["runs"], 3)

    def test_a_workflow_that_is_not_scheduled_is_not_looked_at(self):
        self.assertEqual(self.look([("Live sites", runs_of("failure", "failure", "failure"))], flows={}), [])

    def test_an_unread_snapshot_or_ever_green_answer_opens_and_clears_nothing(self):
        self.look([("Live sites", runs_of("failure", "failure", "failure"))])
        self.assertEqual(self.look(None), [])
        self.assertEqual(self.look([("Live sites", runs_of("failure", "failure", "failure"))], ever_green=A.Answer.UNKNOWN), [])
        self.assertEqual(len(self.items()), 1, "unknown: the item stays")

    def test_the_item_clears_itself_on_the_first_green_run(self):
        self.look([("Live sites", runs_of("failure", "failure", "failure"))])
        acts = self.look([])  # newest run green: the workflow is no longer among the red ones outside the gate
        self.assertEqual(acts, ["cleared Live sites: is no longer failing"])
        self.assertEqual((self.items(), len(self.items("cleared"))), ([], 1))
        (entry,) = self.entries()
        item = f"scheduled_health:{self.items('cleared')[0]['id']}"
        self.assertEqual(A.alert_probe(self.st, item, entry, NOW, {})[0], "its scheduled_health is cleared", "its inbox alert retires with it")
        self.look([("Live sites", runs_of("failure", "failure", "failure"))])
        self.assertEqual(len(self.items()), 1, "a new spell opens a new item")


class StayedRedTest(ScheduledHealthBase):
    def test_a_workflow_that_was_green_but_failed_its_last_five_runs_is_one_item(self):
        self.assertEqual(self.look([("Live sites", runs_of(*["failure"] * 4, "success"))], ever_green=A.Answer.YES), [], "four of five: an ordinary red")
        self.assertEqual(self.look([("Live sites", runs_of(*["failure"] * 5, "success"))], ever_green=A.Answer.YES), ["opened Live sites: stayed-red"])
        (entry,) = self.entries()
        self.assertIn("STAYED RED", entry["verdict"])

    def test_a_green_one_raises_nothing(self):
        self.assertEqual(self.look([("Live sites", runs_of("success", "failure", "failure", "failure", "failure", "failure"))], ever_green=A.Answer.YES), [])
        self.assertEqual((self.items(), self.entries()), ([], []))

    def test_a_never_green_item_that_turned_stayed_red_is_replaced_by_one_of_the_new_kind(self):
        self.look([("Live sites", runs_of("failure", "failure", "failure"))])
        acts = self.look([("Live sites", runs_of(*["failure"] * 5, "success"))], ever_green=A.Answer.YES)
        self.assertEqual(acts, ["cleared Live sites: is now stayed-red", "opened Live sites: stayed-red"])
        self.assertEqual([i["data"]["kind"] for i in self.items()], ["stayed-red"])


class SilenceTest(ScheduledHealthBase):
    def silence(self, key="scheduled:live-sites.yml", secs=None):
        clock = type("TestClock", (A.Clock,), {"time": lambda _s: self.t[0]})()
        args = argparse.Namespace(key=key, silence_for=secs, reason="its fix is underway")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = A.cmd_silence(args, self.st, clock, by="tester")
        return code, out.getvalue()

    def test_a_silenced_item_reaches_the_owner_nowhere_and_an_unknown_key_is_refused(self):
        self.assertEqual(self.silence()[0], 2, "no such item yet")
        self.look([("Live sites", runs_of("failure", "failure", "failure"))])
        (item,) = self.items()
        self.assertEqual(self.silence()[0], 0)
        self.assertEqual(A.silenced_items(self.st, self.t[0]), frozenset({f"scheduled_health:{item['id']}"}))
        rec = {"id": "x", "at": self.t[0], "verdict": item["data"]["text"], "final": True, "alert_item": f"scheduled_health:{item['id']}"}
        self.assertEqual(A.alert_route(rec, self.st, self.t[0])[0], "info", "routed to nobody while silenced")
        self.t[0] += 3 * 3600
        self.assertEqual(A.alert_route(rec, self.st, self.t[0])[0], "owner", "the silence ended")


class TickWiringTest(RedsBase):
    """The red tick runs the pass over the snapshot it holds: the scheduled workflow file on main, its runs from GitHub."""

    WF = "name: Alert backtest\non:\n  schedule:\n    - cron: '0 13 * * *'\n  workflow_dispatch:\njobs:\n  backtest:\n    runs-on: ubuntu-latest\n    steps:\n      - run: x\n"

    def test_the_tick_opens_an_item_for_a_scheduled_workflow_that_never_succeeded(self):
        self.r.write(".github/workflows/alert-backtest.yml", self.WF)
        self.r.commit("the backtest workflow")
        self.r.push()
        self.put("workflows-never-green", "Alert backtest\nalert-backtest.yml\n")
        self.put("runs.json", [run(900 + n, n, "Alert backtest", "alert-backtest.yml", self.sha, conclusion="failure",
                                   created=f"2026-11-19T{10 + n:02d}:00:00Z") for n in (3, 2, 1)]
                 + [run(30, 15, "Main", "main.yml", self.sha), run(39, 19, "Identity model convergence", "identity-model-convergence.yml", self.sha)])
        for rid in (901, 902, 903):
            self.put(f"run-{rid}.json", {"jobs": [{"name": "backtest", "status": "completed", "conclusion": "failure",
                                                   "steps": [{"name": "Backtest", "conclusion": "failure"}]}], "headSha": self.sha,
                                         "url": "u", "number": rid - 900, "status": "completed", "conclusion": "failure",
                                         "workflowName": "Alert backtest"})
            self.put(f"run-{rid}.log", "backtest\tBacktest\t2026-11-19T10:00:00Z FAIL: AlertBacktest\n")
        self.tick(dispatch=True)
        (item,) = self.st.items("scheduled_health", ["open"])
        self.assertEqual((item["data"]["file"], item["data"]["kind"]), ("alert-backtest.yml", "never-green"))
        self.assertEqual(self.reds_of("Alert backtest"), [], "its red stays untracked: the owner item is its one surface")

    def reds_of(self, workflow):
        return [it for it in self.st.items("red") if it["data"]["workflow"] == workflow]


if __name__ == "__main__":
    unittest.main()
