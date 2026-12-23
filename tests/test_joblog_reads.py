"""joblog's reads of a failed run's logs through a fake process runner: gh's retry and refusal rules, the drift key, the
REST slice, the per-job lines and the failure detail -- pinned over the process boundary, whatever the functions' seams."""
import os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from fake_runner import FakeRunner  # noqa: E402

O_R = "o/r"


def done(returncode, stdout="", stderr=""):
    return A.subprocess.CompletedProcess([], returncode, stdout, stderr)


class Gh:
    """A gh that answers each call from a queue (the last answer repeats), recording the argv of every call."""

    def __init__(self, test, *answers):
        self.answers, self.calls = list(answers), []
        self.saved = A.process_runner()
        A.wire_runner(FakeRunner(run=self.run))
        test.addCleanup(A.wire_runner, self.saved)

    def run(self, argv, **kw):
        self.calls.append(list(argv))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if callable(answer):
            return answer(argv)
        return answer


class ApiLogTest(unittest.TestCase):
    def test_the_log_is_the_first_read_that_worked(self):
        gh = Gh(self, done(0, "the log\n"))
        self.assertEqual(A.fetch_job_log_api(O_R, 7), "the log\n")
        self.assertEqual(len(gh.calls), 1)
        self.assertIn("--allow-escape-sequences", gh.calls[0])
        self.assertEqual(gh.calls[0][-1], f"repos/{O_R}/actions/jobs/7/logs")

    def test_a_gh_too_old_for_the_flag_is_asked_again_without_it(self):
        gh = Gh(self, done(1, "", "unknown flag: --allow-escape-sequences"), done(0, "log\n"))
        self.assertEqual(A.fetch_job_log_api(O_R, 7), "log\n")
        self.assertIn("--allow-escape-sequences", gh.calls[0])
        self.assertNotIn("--allow-escape-sequences", gh.calls[1])

    def test_a_refusal_of_escape_sequences_is_a_failed_read_tried_three_times_then_raised_with_its_last_words(self):
        refusal = "the response contains terminal escape sequences; pass the flag\n"
        gh = Gh(self, done(0, refusal, ""))
        with self.assertRaises(RuntimeError) as raised:
            A.fetch_job_log_api(O_R, 7)
        self.assertEqual(len(gh.calls), 3)
        self.assertEqual(str(raised.exception), "the response contains terminal escape sequences; pass the flag")

    def test_a_failed_read_raises_with_stderr_else_stdout_else_the_exit_code(self):
        Gh(self, done(1, "out one\nout two", "err one\nerr two\n"))
        with self.assertRaises(RuntimeError) as raised:
            A.fetch_job_log_api(O_R, 7)
        self.assertEqual(str(raised.exception), "err two")
        Gh(self, done(1, "out one\nout two", ""))
        with self.assertRaises(RuntimeError) as raised:
            A.fetch_job_log_api(O_R, 7)
        self.assertEqual(str(raised.exception), "out two")
        Gh(self, done(4, "", ""))
        with self.assertRaises(RuntimeError) as raised:
            A.fetch_job_log_api(O_R, 7)
        self.assertEqual(str(raised.exception), "exit 4")

    def test_the_last_try_decides_the_error(self):
        Gh(self, done(1, "", "first"), done(1, "", "second"), done(1, "", "third"))
        with self.assertRaises(RuntimeError) as raised:
            A.fetch_job_log_api(O_R, 7)
        self.assertEqual(str(raised.exception), "third")


class RunLogTest(unittest.TestCase):
    def test_a_log_gh_serves_is_read_and_a_failed_read_is_tried_twice(self):
        gh = Gh(self, done(0, "text\n"))
        self.assertEqual(A.read_log(O_R, "5", "--log"), "text\n")
        self.assertEqual(gh.calls[0][:4], [A.GH_CLI, "run", "view", "5"])
        gh = Gh(self, done(1, "ignored", "boom\nreset by peer"), done(0, "second try\n"))
        self.assertEqual(A.read_log(O_R, "5", "--log"), "second try\n")
        self.assertEqual(len(gh.calls), 2)

    def test_two_failed_reads_raise_with_the_last_stderr_line_or_the_exit(self):
        gh = Gh(self, done(1, "stdout is not asked", "boom\nreset by peer"))
        with self.assertRaises(RuntimeError) as raised:
            A.read_log(O_R, "5", "--log")
        self.assertEqual((str(raised.exception), len(gh.calls)), ("reset by peer", 2))
        Gh(self, done(3, "x", ""))
        with self.assertRaises(RuntimeError) as raised:
            A.read_log(O_R, "5", "--log")
        self.assertEqual(str(raised.exception), "exit 3")

    def test_the_attempt_flag_is_passed_for_a_rerun(self):
        gh = Gh(self, done(0, "x"))
        A.fetch_failed_log(O_R, 5, 2)
        self.assertEqual(gh.calls[0][4:7], ["--log-failed", "--attempt", "2"])


def rest_text(*rows):
    return "".join(f"2026-11-10T{t}.1Z {l}\n" for t, l in rows)


JOB = {"name": "build", "databaseId": 11, "steps": [
    {"name": "Setup", "conclusion": "success", "startedAt": "2026-11-10T07:00:00Z", "completedAt": "2026-11-10T07:00:09Z"},
    {"name": "Test", "conclusion": "failure", "startedAt": "2026-11-10T07:01:00Z", "completedAt": "2026-11-10T07:05:00Z"}]}


class DriftKeyTest(unittest.TestCase):
    DRIFT = {"name": "takes (uk)", "databaseId": 9}

    def test_a_job_that_is_no_drift_row_has_no_key_and_no_note(self):
        gh = Gh(self, done(0, "x"))
        self.assertEqual(A.drift_key(O_R, self.DRIFT, "plain error"), (None, None))
        self.assertEqual(A.drift_key(O_R, {"name": "t"}, "3 flip(s) on the way"), (None, None))
        self.assertEqual(A.drift_key(O_R, self.DRIFT, ""), (None, None))
        self.assertEqual(gh.calls, [], "no log was read")

    def test_the_flipped_listings_key_the_red(self):
        log = "takes\tStep\t## uk flips: 1\ntakes\tStep\t      Odeon | Some Film: none [seed 1]\n"
        Gh(self, done(0, log))
        key, note = A.drift_key(O_R, self.DRIFT, "1 flip(s) on the way")
        self.assertEqual((key, note), ("flips: uk:odeon|some film: none", None))

    def test_an_unread_log_is_said_and_never_keyed(self):
        Gh(self, done(1, "", "gh broke"))
        key, note = A.drift_key(O_R, self.DRIFT, "1 flip(s) on the way")
        self.assertIsNone(key)
        self.assertEqual(note, "      (LOG UNREADABLE: takes (uk)'s flipped listings: gh broke; keyed by its seed line "
                               "like any drift row until they are read, read again next time)")

    def test_a_log_naming_no_listing_is_keyed_by_its_first_line(self):
        Gh(self, done(0, "nothing here\n"))
        self.assertEqual(A.drift_key(O_R, self.DRIFT, "1 flip(s) on the way"),
                         (None, "      (no flipped listing named in takes (uk)'s log: keyed by its first error line)"))


class JobLogDecisionsTest(unittest.TestCase):
    """The pure decisions drift_key, job_log_lines and failed_jobs_log read through, with no gh behind them."""

    def test_a_drift_log_is_keyed_by_its_listings_or_says_it_names_none(self):
        log = "takes\tStep\t## uk flips: 1\ntakes\tStep\t      Odeon | Some Film: none [seed 1]\n"
        self.assertEqual(A.drift_key_of_log(log, "takes (uk)"), ("flips: uk:odeon|some film: none", None))
        self.assertEqual(A.drift_key_of_log("nothing\n", "takes (uk)"),
                         (None, "      (no flipped listing named in takes (uk)'s log: keyed by its first error line)"))

    def test_a_whole_log_gives_its_annotations_first_else_its_relevant_lines(self):
        annotated = "a\n::error title=Boom::it broke\nb\n"
        self.assertEqual(A.whole_log_lines(annotated, "j", 5), (["::error title=Boom::it broke"], True))
        lines, was_annotated = A.whole_log_lines("a\nb\n", "j", 5)
        self.assertFalse(was_annotated)
        self.assertIsInstance(lines, list)
        self.assertEqual(A.whole_log_lines("", "j", 5)[1], False)

    def test_each_failed_job_takes_its_name_s_lines_once_and_the_rest_are_unmatched(self):
        by_job = {"a": ["a1"], "b": ["b1"], "c": ["c1", "c2"]}
        jobs = [{"name": "a"}, {"name": "a"}, {"name": "b"}, {}]
        per_job, rest = A.lines_per_failed_job(jobs, by_job)
        self.assertEqual([(j.get("name"), lines) for j, lines in per_job], [("a", ["a1"]), ("a", []), ("b", ["b1"]), (None, [])])
        self.assertEqual(rest, ["c1", "c2"])
        self.assertEqual(by_job, {"a": ["a1"], "b": ["b1"], "c": ["c1", "c2"]}, "the caller's map is left as it was")


class JobSliceTest(unittest.TestCase):
    def test_the_failed_steps_window_of_the_rest_log_is_cut_out_as_gh_prints_it(self):
        Gh(self, done(0, rest_text(("07:00:01", "setup line"), ("07:01:30", "boom"), ("07:04:59", "last"))))
        lines, note = A.job_failed_slice(O_R, JOB)
        self.assertEqual(lines, ["build\tTest\t2026-11-10T07:01:30.1Z boom", "build\tTest\t2026-11-10T07:04:59.1Z last"])
        self.assertIsNone(note)

    def test_a_log_that_stops_minutes_before_its_failed_step_ended_is_truncated(self):
        Gh(self, done(0, rest_text(("07:01:30", "boom"), ("07:02:00", "cut off"))))
        lines, note = A.job_failed_slice(O_R, JOB)
        self.assertEqual(note, "LOG TRUNCATED: build's log ends 2026-11-10T07:02:00Z, its failed step ended 2026-11-10T07:05:00Z")
        self.assertEqual(len(lines), 2)

    def test_steps_with_no_times_give_the_whole_log_under_the_first_failed_step(self):
        job = {"name": "build", "databaseId": 11, "steps": [{"name": "Test", "conclusion": "failure"}]}
        Gh(self, done(0, "a\nb\n"))
        self.assertEqual(A.job_failed_slice(O_R, job), (["build\tTest\ta", "build\tTest\tb"], None))
        job = {"name": "build", "databaseId": 11}
        Gh(self, done(0, "a\n"))
        self.assertEqual(A.job_failed_slice(O_R, job), (["build\t-\ta"], None))


class JobLinesTest(unittest.TestCase):
    ERRORS = "build\tTest\t##[error]boom happened\nbuild\tTest\tplain\n"

    def test_no_database_id_reads_nothing(self):
        gh = Gh(self, done(0, "x"))
        unread, annotated = [], []
        self.assertEqual(A.job_log_lines(O_R, 1, {"name": "j"}, 5, unread, annotated), [])
        self.assertEqual(A.job_log_lines(O_R, 1, "just a name", 5, unread, annotated), [])
        self.assertEqual((gh.calls, unread, annotated), ([], [], []))

    def test_an_unread_log_is_reported_and_gives_no_lines(self):
        Gh(self, done(1, "", "gh broke"))
        unread, annotated = [], []
        self.assertEqual(A.job_log_lines(O_R, 1, {"name": "j", "databaseId": 3}, 5, unread, annotated), [])
        self.assertEqual((unread, annotated), (["gh broke"], []))

    def test_the_error_annotations_come_first_and_are_flagged(self):
        Gh(self, done(0, "j\tS\t::error title=T::it broke\nj\tS\tother\nj\tS\t::error ::second\n"))
        unread, annotated = [], []
        lines = A.job_log_lines(O_R, 1, {"name": "j", "databaseId": 3}, 1, unread, annotated)
        self.assertEqual((lines, annotated, unread), (["::error title=T::it broke"], [True], []))

    def test_without_annotations_the_strong_lines_are_taken_and_the_flag_is_false(self):
        Gh(self, done(0, "j\tS\tcompiling\nj\tS\t*** FAILED ***\nj\tS\tdone\n"))
        annotated = []
        lines = A.job_log_lines(O_R, 1, {"name": "j", "databaseId": 3}, 5, None, annotated)
        self.assertEqual(annotated, [False])
        self.assertIn("*** FAILED ***", lines)

    def test_a_gh_failing_to_serve_the_rest_log_falls_back_to_the_run_zip(self):
        calls = []

        def answer(argv):
            calls.append(argv)
            return done(1, "", "no rest") if "api" in argv else done(0, "j\tS\tfrom the zip: assertion failed\n")
        Gh(self, answer)
        lines = A.job_log_lines(O_R, 1, {"name": "j", "databaseId": 3}, 5)
        self.assertEqual(lines, ["from the zip: assertion failed"])
        self.assertTrue(any("--job" in c for c in calls))


class HookLinesTest(unittest.TestCase):
    def test_a_precommit_runs_blocking_lines_are_kept_up_to_four_a_tail(self):
        log = ("hook\tS\tstarting\nhook\tS\tblocked by: scripttests\nhook\tS\t\u2717 one\nhook\tS\t\u2717 two\n"
               "hook\tS\tpassing subtest\nhook\tS\texpected: 1\nhook\tS\tactual: 2\n")
        Gh(self, done(0, log))
        self.assertEqual(A.hook_lines(O_R, 1, {"databaseId": 3}, 1), ["blocked by: scripttests", "\u2717 one", "\u2717 two", "expected: 1"])

    def test_a_log_with_no_block_marker_or_none_to_read_gives_nothing(self):
        gh = Gh(self, done(0, "hook\tS\t\u2717 only a cross\n"))
        self.assertEqual(A.hook_lines(O_R, 1, {"databaseId": 3}, 5), [])
        self.assertEqual(A.hook_lines(O_R, 1, {"name": "no id"}, 5), [])
        self.assertEqual(len(gh.calls), 1)
        Gh(self, done(1, "", "down"))
        self.assertEqual(A.hook_lines(O_R, 1, {"databaseId": 3}, 5), [])


class FailureDetailTest(unittest.TestCase):
    def test_nothing_failed_or_no_tail_says_nothing_and_reads_nothing(self):
        gh = Gh(self, done(0, "x"))
        self.assertEqual(A.failure_detail(O_R, 1, [], 5), [])
        self.assertEqual(A.failure_detail(O_R, 1, [{"name": "j"}], 0), [])
        self.assertEqual(gh.calls, [])

    def test_an_unreadable_failed_log_is_one_line(self):
        Gh(self, done(1, "", "gh broke"))
        self.assertEqual(A.failure_detail(O_R, 1, [{"name": "j", "databaseId": 3, "conclusion": "failure"}], 5),
                         ["  (could not read the failed log: gh broke)"])

    def test_each_job_gets_its_relevant_lines_or_the_empty_head(self):
        log = "build\tTest\tstarting\nbuild\tTest\t[error] boom\nbuild\tTest\ttrailer\n"
        Gh(self, done(0, log))
        out = A.failure_detail(O_R, 1, [{"name": "build", "databaseId": 3}, "other"], 5)
        self.assertEqual(out[:2], ["  -- build: last 1 relevant line(s)", "     [error] boom"])
        self.assertTrue(out[2].startswith("  -- other: no FAILED/error/assert line in its log"), out)
        self.assertEqual(len(out), 3)

    def test_a_job_with_no_line_has_its_whole_log_read_for_its_annotations(self):
        def answer(argv):
            return done(0, "j\tS\t::error ::the real reason\n") if "api" in argv else done(0, "")
        Gh(self, answer)
        out = A.failure_detail(O_R, 1, [{"name": "j", "databaseId": 3}], 5)
        self.assertEqual(out, ["  -- j: last 1 relevant line(s)", "     ::error ::the real reason"])

    def test_the_whole_log_reads_are_bounded_per_call(self):
        reads = []

        def answer(argv):
            reads.append(argv)
            return done(0, "") if "run" in argv else done(0, "")
        Gh(self, answer)
        jobs = [{"name": f"j{i}", "databaseId": i + 1} for i in range(A.MAX_JOB_LOG_FETCHES + 3)]
        A.failure_detail(O_R, 1, jobs, 5)
        whole = [r for r in reads if "api" in r and "/logs" in r[-1]]
        self.assertEqual(len(whole), A.MAX_JOB_LOG_FETCHES)


class FailedJobsLogTest(unittest.TestCase):
    def test_a_job_gh_left_unmapped_is_read_through_rest_and_its_shortfall_noted(self):
        job = {"name": "build", "databaseId": 11, "conclusion": "failure", "steps": JOB["steps"]}

        def answer(argv):
            if "api" in argv:
                return done(0, rest_text(("07:01:30", "boom")))
            return done(0, "build\tUNKNOWN STEP\twhole job\nother\tStep\tkept\n")
        Gh(self, answer)
        notes = []
        text = A.failed_jobs_log(O_R, 5, [job], None, notes)
        self.assertEqual(text, "build\tTest\t2026-11-10T07:01:30.1Z boom\nother\tStep\tkept\n")
        self.assertEqual(notes, ["LOG TRUNCATED: build's log ends 2026-11-10T07:01:30Z, its failed step ended 2026-11-10T07:05:00Z"])

    def test_gh_failing_with_every_job_unread_raises_gh_error(self):
        def answer(argv):
            return done(1, "", "no rest") if "api" in argv else done(1, "", "gh down")
        Gh(self, answer)
        notes = []
        with self.assertRaises(RuntimeError) as raised:
            A.failed_jobs_log(O_R, 5, [{"name": "build", "databaseId": 11, "conclusion": "failure"}], None, notes)
        self.assertEqual(str(raised.exception), "gh down")
        self.assertEqual(notes, ["LOG UNREADABLE: build: no rest"])

    def test_a_rest_read_that_works_saves_a_gh_failure(self):
        def answer(argv):
            return done(0, "2026-11-10T07:01:30.1Z boom\n") if "api" in argv else done(1, "", "gh down")
        Gh(self, answer)
        text = A.failed_jobs_log(O_R, 5, [{"name": "build", "databaseId": 11, "conclusion": "failure"}])
        self.assertEqual(text, "build\t-\t2026-11-10T07:01:30.1Z boom\n")


if __name__ == "__main__":
    unittest.main()
