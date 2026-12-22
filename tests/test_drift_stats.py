"""MAIN'S DRIFT ROWS ARE THE DRIFT CHECK (the owner, 2026-12-03: "remove it from landing check"): a batch with identity
changes lands on its other checks and dispatches no drift run; Main's drift reds are counted per landed change with
the hours each took to fix (driftredstats: `agentctl analyze --type drift`, the weekly DRIFT REDS line)."""
import argparse, io, os, stat, sys, tempfile, types, unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A, Repo, sh  # noqa: E402
from fake_clock import FakeClock  # noqa: E402

FAKE_DRIFT = """#!/bin/sh
echo "$@" >> "$FAKE_DRIFT_DISPATCHES"
echo 4242
exit 0
"""
HOUR = 3600.0


class IdentityBatchTest(unittest.TestCase):
    """A batch holding two identity-model commits used to run scripts/identity-drift-ci on its tip (50-110 min)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = os.path.realpath(self.tmp.name)
        self.saved = {k: os.environ.get(k) for k in ("AGENTCTL_STATE_ROOT", "FAKE_DRIFT_DISPATCHES")}
        os.environ["AGENTCTL_STATE_ROOT"] = os.path.join(t, "state")
        os.environ["FAKE_DRIFT_DISPATCHES"] = os.path.join(t, "dispatches.log")
        self.r = Repo(t)
        self.base = sh(self.r.path, "git", "rev-parse", "HEAD")
        self.d = os.path.join(t, "wstate")
        os.makedirs(os.path.join(self.d, "entries"))
        self.st = A.Store(path=os.path.join(t, "store.db"), clock=A.epoch_now)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def change(self, path):
        self.r.write(path, f"{path}\n")
        self.r.commit(f"change {path}")
        return sh(self.r.path, "git", "rev-parse", "HEAD")

    def test_the_identity_model_paths(self):
        hits = {p: bool(A.identity_model_commits(self.r.path, [self.change(p)])) for p in (
            "identity/src/main/scala/Take.scala", "worker/src/main/scala/services/identity/Resolve.scala",
            "worker/src/test/scala/scripts/IdentityDriftCheck.scala", "worker/src/main/scala/web/Page.scala",
            "worker/src/test/scala/services/identity/ResolveSpec.scala", "docs/identity.md")}
        self.assertEqual([p for p, v in hits.items() if v],
                         ["identity/src/main/scala/Take.scala", "worker/src/main/scala/services/identity/Resolve.scala",
                          "worker/src/test/scala/scripts/IdentityDriftCheck.scala"])

    def test_a_batch_with_identity_changes_pushes_on_its_check_and_dispatches_no_drift_run(self):
        self.r.write("scripts/identity-drift-ci", FAKE_DRIFT)
        path = os.path.join(self.r.path, "scripts", "identity-drift-ci")
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        self.r.commit("drift script")
        self.change("identity/a.scala")
        tip = self.change("identity/b.scala")
        it = self.st.put_item("batch", "k#1", "checking", {"members": [], "tip": tip, "base": self.base, "cls": "check"})
        r = types.SimpleNamespace(repo=self.r.path, d=self.d, tree=self.r.path, base=self.base, tip=tip, st=self.st, it=it,
                                  bid="k#1", members=[], runs={}, clock=FakeClock(100.0), reread=lambda: None)
        self.assertEqual(A.BatchCheckStage(r, inbox=None).passed(), 0)
        self.assertFalse(os.path.exists(os.environ["FAKE_DRIFT_DISPATCHES"]), "a drift run was dispatched")
        item = self.st.item("batch", "k#1")
        self.assertEqual(item["state"], "pushing")
        self.assertFalse(hasattr(A, "batch_drift_check"))


def red(sha, opened, state="verified", fixed=None, jobs=("takes-drift-1 (germany)",), kind="test"):
    return {"id": f"r-{sha}", "state": state, "entered_at": fixed if fixed is not None else opened + 1,
            "data": {"kind": kind, "jobs": list(jobs), "opened_at": opened, "last_run": {"headSha": sha}}}


class DriftRedStatsTest(unittest.TestCase):
    def test_a_red_per_landed_change_and_the_hours_to_fix(self):
        reds = [red("aaa", 10 * HOUR, fixed=12 * HOUR), red("bbb", 20 * HOUR, fixed=26 * HOUR),
                red("bbb", 21 * HOUR, "cleared", fixed=22 * HOUR, jobs=("takes-drift-2 (poland)",)),
                red("ccc", 30 * HOUR, state="open")]
        rep = A.drift_report(reds, 0.0, 33 * HOUR)
        self.assertEqual((rep["reds"], rep["changes"], rep["fixed"], rep["open"]), (4, 3, 3, 1))
        self.assertAlmostEqual(rep["median_hours_to_fix"], 2.0)
        self.assertAlmostEqual(rep["max_hours_to_fix"], 6.0)
        self.assertAlmostEqual(rep["rows"][-1]["open_hours"], 3.0)

    def test_only_takes_drift_reds_that_judged_something_count(self):
        reds = [red("a", HOUR, jobs=("takes (germany)",)), red("b", HOUR, kind="infra"), red("c", HOUR),
                red("d", HOUR, jobs=("stuck",))]
        self.assertEqual([r["sha"] for r in A.drift_report(reds, 0.0, 9 * HOUR)["rows"]], ["c"])

    def test_the_window_leaves_older_reds_out(self):
        rep = A.drift_report([red("old", HOUR), red("new", 50 * HOUR)], 10 * HOUR, 60 * HOUR)
        self.assertEqual([r["sha"] for r in rep["rows"]], ["new"])

    def run_analyze(self, st, **kw):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = A.cmd_analyze(argparse.Namespace(since=0, type="drift", json=False, tsv=False, **kw), st, lambda: 100 * HOUR)
        self.assertEqual(rc, 0)
        return out.getvalue().splitlines()

    def test_analyze_type_drift_prints_the_counts_and_each_red(self):
        st = A.Store(path=os.path.join(tempfile.mkdtemp(), "store.db"), clock=A.epoch_now)
        st.put_item("red", "r1", "verified", red("abcdef0123456789", 10 * HOUR)["data"])
        lines = self.run_analyze(st)
        self.assertTrue(lines[0].startswith("main's drift reds: 1 on 1 landed change(s)"), lines[0])
        self.assertIn("abcdef0123", lines[1])
        self.assertEqual(len(lines), 2)

    def test_the_weekly_summary_names_the_drift_reds_once_a_week(self):
        st = A.Store(path=os.path.join(tempfile.mkdtemp(), "store.db"), clock=A.epoch_now)
        st.put_item("red", "r1", "verified", red("abc", 10.0 ** 6 - HOUR)["data"])
        said = []
        write = lambda line, lines: said.append(line)  # noqa: E731
        self.assertIsNotNone(A.weekly_drift_stats(st, 10.0 ** 6, write))
        self.assertIsNone(A.weekly_drift_stats(st, 10.0 ** 6 + HOUR, write))
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("DRIFT REDS (7 d): 1 on 1 landed change(s)"), said[0])


if __name__ == "__main__":
    unittest.main()
