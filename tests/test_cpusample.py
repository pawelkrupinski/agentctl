"""THE CPU SAMPLER and `agentctl gov spikes` (the owner, 2027-01-02: "add better / more cpu usage stats ... more
interested in sustained spikes than total usage"): each pass records the busiest processes' cores over its gap, the
ticket above each and its project; the report finds the sustained episodes and who held them, and the untracked long
runners the governor cannot see."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402,F401 (puts lib on the path)
from harness import fixed_machine  # noqa: E402

from agentctl import cpusample as S  # noqa: E402
from agentctl import cpuspikes as R  # noqa: E402
from agentctl import cpusamplefiles as F  # noqa: E402
from agentctl.psparse import PsRow  # noqa: E402

COLS = ("pid", "ppid", "rss", "time", "etime", "command")


def row(pid, cpu_seconds, etime="10:00", args="x", ppid=1, rss=1024):
    return PsRow(pid=pid, ppid=ppid, rss=rss, cpu_seconds=cpu_seconds, etime=etime, args=args)


class ProjectTest(unittest.TestCase):
    def test_the_working_directory_decides_first(self):
        self.assertEqual(S.project_of("/Users/p/bitcashier/dashboard/.worktrees/a/mobile/android", "java", ""),
                         "bitcashier-mobile")
        self.assertEqual(S.project_of("/Volumes/kinowo-cache/bitcashier/worktrees/core-x", "java", ""), "bitcashier-core")
        self.assertEqual(S.project_of("/Volumes/kinowo-cache/agentctl-prepush/agentctl-prepush.X/tree", "python3", ""),
                         "agentctl")
        self.assertEqual(S.project_of("/Users/p/projects/wt/movies-x", "java", ""), "movies")

    def test_then_the_command_then_the_ticket_label(self):
        self.assertEqual(S.project_of("", "/x/actions-runner/bin/Runner.Worker", ""), "ci-runner")
        self.assertEqual(S.project_of("", "java", "bitcashier-core-zio"), "bitcashier-core")
        self.assertEqual(S.project_of("", "/usr/libexec/something", ""), "other")


class CoresTest(unittest.TestCase):
    def test_cores_are_the_cpu_seconds_delta_over_the_gap(self):
        got = S.process_cores({"7": 100.0}, [row(7, 140.0)], 20.0)
        self.assertEqual([(r.pid, c) for r, c in got], [(7, 2.0)])

    def test_a_process_born_in_the_gap_is_measured_over_its_own_age(self):
        got = S.process_cores({}, [row(8, 15.0, etime="00:05")], 20.0)
        self.assertEqual([c for _, c in got], [3.0])

    def test_a_reused_pid_is_not_a_negative_delta(self):
        got = S.process_cores({"9": 500.0}, [row(9, 10.0, etime="00:10")], 20.0)
        self.assertEqual([c for _, c in got], [1.0])

    def test_the_record_lists_the_busiest_with_their_ticket_and_project(self):
        rows = [row(10, 60.0, args="python3 tests/run.py --worker"), row(11, 80.0, ppid=10, args="child"),
                row(12, 2.0, args="idle"), row(13, 40.0, args="java sbt")]
        tickets = [{"pid": 10, "id": "t-suite.lock", "label": "tests/run.py /w", "cores": 8, "cwd": "/Users/p/bin-wt/x"}]
        facts = S.SampleFacts(1000.0, 20.0, 9.5, 11.0, rows)
        rec = S.sample_record(facts, {"10": 20.0, "11": 40.0, "12": 1.0, "13": 0.0}, lambda pids: {13: "/Users/p/projects/movies"}, tickets)
        self.assertEqual([(p["pid"], p["cores"], p["ticket"], p["project"]) for p in rec["procs"]],
                         [(10, 2.0, "t-suite.lock", "agentctl"), (11, 2.0, "t-suite.lock", "agentctl"),
                          (13, 2.0, None, "movies")])
        self.assertEqual((rec["busy"], rec["load1"], rec["charged"]), (9.5, 11.0, 8.0))

    def test_a_gap_past_the_bound_measures_nobody(self):
        facts = S.SampleFacts(1000.0, S.GAP_MAX + 1, 1.0, 1.0, [row(1, 500.0)])
        self.assertEqual(S.sample_record(facts, {"1": 0.0}, lambda pids: {}, [])["procs"], [])


class PassTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = os.environ.get("AGENTCTL_GOV_DIR")
        os.environ["AGENTCTL_GOV_DIR"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("AGENTCTL_GOV_DIR", None) if self.saved is None else os.environ.__setitem__("AGENTCTL_GOV_DIR", self.saved)
        self.tmp.cleanup()

    def machine(self, cpu):
        return fixed_machine(busy=15.0, ps_cols=list(COLS), ps=f"42 1 2048 {cpu} 01:00:00 java -jar sbt.jar\n",
                             cwds={"42": "/Users/p/bitcashier/core"})

    def test_passes_are_throttled_and_appended(self):
        self.assertIsNotNone(S.cpu_sample_pass(self.machine("10:00"), now_=1000.0))
        self.assertIsNone(S.cpu_sample_pass(self.machine("10:00"), now_=1010.0), "within SAMPLE_EVERY: no pass")
        rec = S.cpu_sample_pass(self.machine("10:40"), now_=1020.0)
        self.assertEqual([(p["pid"], p["cores"], p["project"]) for p in rec["procs"]], [(42, 2.0, "bitcashier-core")])
        lines = open(F.samples_path()).read().splitlines()
        self.assertEqual([json.loads(line)["at"] for line in lines], [1000.0, 1020.0])

    def test_the_file_rotates_at_its_bound(self):
        path = F.samples_path()
        with open(path, "w") as f:
            f.write("x" * F.ROTATE_BYTES)
        F.append_sample(path, {"at": 1})
        self.assertEqual(os.path.getsize(path + ".1"), F.ROTATE_BYTES)
        self.assertEqual(open(path).read(), '{"at":1}\n')


def sample(at, busy, procs=(), gap=20.0):
    return {"at": at, "gap": gap, "busy": busy, "procs": list(procs)}


def proc(pid, cores, project="movies", ticket=None, label="", cmd="java x"):
    return {"pid": pid, "cores": cores, "project": project, "ticket": ticket, "label": label, "cmd": cmd}


class SpikesTest(unittest.TestCase):
    def test_an_episode_is_a_sustained_run_above_the_threshold(self):
        s = [sample(i * 20.0, 16 if 3 <= i < 20 else 4) for i in range(30)]
        s += [sample(1000 + i * 20.0, 16) for i in range(3)]  # a minute's burst: no episode
        runs = R.episodes(s, 14, 5)
        self.assertEqual([(r[0], r[-1]) for r in runs], [(3, 19)])

    def test_a_short_dip_does_not_split_an_episode(self):
        s = [sample(i * 20.0, 4 if i == 8 else 16) for i in range(20)]
        self.assertEqual(len(R.episodes(s, 14, 5)), 1)

    def test_contributors_are_core_minutes_tracked_or_not(self):
        s = [sample(i * 20.0, 16, [proc(1, 6, "movies", "t1", "sbt-warm"), proc(2, 3, "bitcashier-mobile", cmd="xctest a b")])
             for i in range(18)]
        text = "\n".join(R.spikes_report(s, 14, 5))
        self.assertIn("1 episode(s)", text)
        self.assertIn("36.0 core-min  movies               tracked   sbt-warm", text)
        self.assertIn("18.0 core-min  bitcashier-mobile    untracked xctest a", text)

    def test_untracked_long_runners_are_named(self):
        s = [sample(i * 20.0, 5, [proc(7, 2, "bitcashier-mobile", cmd="xctest"), proc(8, 2, ticket="t")]) for i in range(50)]
        longs = R.long_runners(s, R.spans(s))
        self.assertEqual([(pid, round(minutes)) for pid, _, _, minutes, _ in longs], [(7, 17)])

    def test_records_are_read_back_in_order_a_torn_line_skipped(self):
        lines = ['{"at": 30, "busy": 1}\n', '{"at": 10, "bu', '{"at": 20, "busy": 2}\n', '{"at": 5}\n', '[1]\n']
        self.assertEqual([r["at"] for r in R.parse_samples(lines, 10)], [20, 30])

    def test_idle_memory_holders_are_named(self):
        big = dict(proc(5, 0.01, "movies", cmd="java sbt"), rss_mb=6144)
        busy = dict(proc(6, 2.0, "movies", cmd="java busy"), rss_mb=6144)
        s = [sample(i * 20.0, 3, [big, busy]) for i in range(50)]
        self.assertEqual([(pid, gb) for pid, _, _, _, gb in R.idle_holders(s, R.spans(s))], [(5, 6.0)])

    def test_the_memory_holders_are_listed_beside_the_busiest(self):
        rows = [row(1, 40.0, rss=100), row(2, 0.0, rss=8 * 1024 * 1024), row(3, 0.0, rss=100 * 1024)]
        got = S.top_processes(S.process_cores({"1": 0.0, "2": 0.0, "3": 0.0}, rows, 20.0))
        self.assertEqual([r.pid for r, _ in got], [1, 2])

    def test_repeated_runs_sum_their_charged_core_minutes(self):
        admits = [{"id": f"t{i}", "label": "suite /w", "cores": 8, "at": 100.0 + i} for i in range(3)]
        admits += [{"end": 100.0 + i + 60, "id": f"t{i}"} for i in range(2)]
        admits += [{"id": "u", "label": "once", "cores": 1, "at": 100.0}]
        self.assertEqual(R.repeated_runs(admits, 0), [("suite /w", 3, 16.0, 1)])

    def test_windows_compare_a_labels_runs_charge_use_and_memory(self):
        day = 24 * 3600.0
        admits = [{"id": "a", "label": "bitcashier-android", "cores": 4, "at": 2 * day - 600},
                  {"end": 2 * day - 300, "id": "a"},
                  {"id": "b", "label": "bitcashier-android", "cores": 4, "at": day - 600}, {"end": day - 540, "id": "b"},
                  {"id": "c", "label": "other", "cores": 8, "at": day - 600}]
        s = [sample(2 * day - 400, 5, [dict(proc(1, 3, label="bitcashier-android", ticket="a"), rss_mb=2048)])]
        self.assertEqual(R.window_row(admits, s, "android", day, 2 * day), (1, 5.0, 20.0, 1.0, 2.0))
        self.assertEqual(R.window_row(admits, s, "android", 0, day), (1, 1.0, 4.0, 0, 0.0))
        lines = R.window_lines(admits, s, "android", 2 * day, 24, 2)
        self.assertEqual(len(lines), 4)

    def test_no_samples_says_so(self):
        self.assertIn("no CPU samples", R.spikes_report([], 14, 5)[0])


if __name__ == "__main__":
    unittest.main()
