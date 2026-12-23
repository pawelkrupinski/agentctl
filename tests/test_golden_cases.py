"""The golden cases' own rules (golden_cases.py): what may never move a digest, and what always does."""
import ast, glob, os, sys, threading, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from golden_cases import OffKeyDraw, StaleCase, Unclassified, digest  # noqa: E402
from golden_calls import EFFECT, READ, STREAM  # noqa: E402


class ForeignThreadTest(unittest.TestCase):
    """#289 / #285 (2026-11-26): park_duty's and refresh_pinned_recording's digests moved in one suite run and held in
    the next. A golden records EVERY call to the names it fakes (epoch_now, env_number, write_json, err, ...), from any
    thread, and each call draws from the case's random stream: a thread an earlier test left running in the worker
    (status.py's and core.py's bounded reads outlive their join on purpose) that read a knob or the clock mid-digest
    was recorded into the case, and shifted every value drawn after it. Only the case's own thread is the case."""

    @staticmethod
    def build(case):
        case.fake("env_number", lambda rng, name, default: rng.random())
        return ()

    def test_a_call_from_another_thread_is_not_the_cases(self):
        def run(stray):
            def go():
                if stray:  # another test's leftover thread reading a knob while the case runs
                    t = threading.Thread(target=A.knob_park_digest_days)
                    t.start()
                    t.join()
                return A.knob_park_digest_days(), A.knob_park_digest_days()
            return lambda A: go
        self.assertEqual(digest(A, "quiet", self.build, run(False), n=50), digest(A, "stray", self.build, run(True), n=50))

    def test_the_stray_thread_reads_the_real_collaborator(self):
        got = []

        def go():
            t = threading.Thread(target=lambda: got.append(A.knob_park_digest_days()))
            t.start()
            t.join()
            return None
        digest(A, "stray", self.build, lambda A: go, n=3)
        self.assertEqual(got, [A.PARK_DIGEST_DAYS] * 3)



def reading(case):
    case.fake("read_record", lambda rng, path: rng.randint(0, 9))  # a read (golden_calls.READ)
    case.fake("write_json", lambda rng, path, data: None)  # an effect (golden_calls.EFFECT)
    return ()


def runs(body):
    return lambda A: lambda: body(A)


class ReadsAreNotDigestedTest(unittest.TestCase):
    """The digest is the effects and the result (2026-12-23): a read added, dropped, repeated or moved changes no answer
    and no digest; an effect dropped, moved or changed does."""

    @staticmethod
    def of(body):
        return digest(A, "reads", reading, runs(body), n=200)

    def test_a_pure_read_moved_or_repeated_keeps_the_digest(self):
        def a_then_b(A):
            a, b = A.read_record("/a"), A.read_record("/b")
            A.write_json("/out", [a, b])

        def b_then_a_twice(A):
            b, a = A.read_record("/b"), A.read_record("/a")
            A.read_record("/a")
            A.read_record("/unused")
            A.write_json("/out", [a, b])
        self.assertEqual(self.of(a_then_b), self.of(b_then_a_twice))

    def test_an_effect_dropped_moved_or_changed_moves_the_digest(self):
        def both(A):
            a = A.read_record("/a")
            A.write_json("/x", a)
            A.write_json("/y", a)

        def dropped(A):
            A.write_json("/x", A.read_record("/a"))

        def moved(A):
            a = A.read_record("/a")
            A.write_json("/y", a)
            A.write_json("/x", a)

        def changed(A):
            a = A.read_record("/a")
            A.write_json("/x", a)
            A.write_json("/y", a + 1)
        digests = [self.of(f) for f in (both, dropped, moved, changed)]
        self.assertEqual(len(set(digests)), 4, digests)

    def test_a_read_answer_used_differently_moves_the_digest(self):
        self.assertNotEqual(self.of(lambda A: A.read_record("/a")), self.of(lambda A: A.read_record("/a") + 1))

    def test_a_stream_answers_each_call_afresh(self):
        def polls(case):
            case.fake("stalled", lambda rng, *a: rng.random())  # a stream (golden_calls.STREAM)
            return ()
        got = []
        digest(A, "stream", polls, runs(lambda A: got.append((A.stalled("w"), A.stalled("w")))), n=20)
        self.assertTrue(any(first != second for first, second in got), got)


class TheCallTableTest(unittest.TestCase):
    def test_an_unclassified_call_is_refused(self):
        def build(case):
            case.saved.setdefault("iso_at", A.iso_at)  # restored after the case
            A.iso_at = case.recorded("no_such_call_name", lambda rng, t: "T")
            return ()

        def swallowing(A):  # the function under test catching what the fake raised does not hide it
            try:
                A.iso_at(0.0)
            except Exception:
                pass
        with self.assertRaises(Unclassified):
            digest(A, "unclassified", build, runs(swallowing), n=1)

    def test_a_draw_outside_every_recorded_fake_is_refused(self):
        def build(case):
            reading(case)
            return (case.rng,)
        with self.assertRaises(OffKeyDraw):
            digest(A, "offkey", build, lambda A: lambda rng: rng.random(), n=1)

    def test_the_sets_are_disjoint(self):
        self.assertFalse(READ & STREAM or READ & EFFECT or STREAM & EFFECT)

    def test_every_row_names_a_call_a_golden_case_makes(self):
        """No stale row: each name is spelled in a golden suite, so a fake renamed or gone leaves no row behind.
        Scanned: every tests/test_restructure*.py."""
        files = sorted(glob.glob(os.path.join(HERE, "test_restructure*.py")))
        self.assertGreaterEqual(len(files), 10, files)
        trees = [ast.parse(open(f).read()) for f in files]
        words = {n.id for t in trees for n in ast.walk(t) if isinstance(n, ast.Name)} | \
            {n.attr for t in trees for n in ast.walk(t) if isinstance(n, ast.Attribute)} | \
            {n.name for t in trees for n in ast.walk(t) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        literals = {n.value for t in trees for n in ast.walk(t) if isinstance(n, ast.Constant) and isinstance(n.value, str)}

        def named(name):
            """the name spelled; a dotted one (`<object>.<method>`, the methods are the code's to call): its object
            spelled -- a probe's name, a module patched (case.patch(os.path, ...) is `posixpath.<method>`), or an
            f-string's `<object>.` / `.<method>` piece"""
            if name in literals:
                return True
            head, _, attr = name.partition(".")
            return bool(attr) and (head in literals | words | set(sys.modules) or f"{head}." in literals or f".{attr}" in literals)
        self.assertEqual(sorted(n for n in READ | STREAM | EFFECT if not named(n)), [])

    # What a READ's own body may never call: a store mutation, a file or directory written or removed, a process
    # killed, a wait, an owner told -- the calls that make a function an effect whatever it returns.
    WRITES = frozenset({
        "transition", "put_item", "update_item", "submit", "meta_set", "set_meta", "acquire", "renew", "revoke",
        "close_offer", "take_delivery", "write_json", "write_json_file", "write_text", "makedirs", "unlink", "remove",
        "rename", "killpg", "sleep", "fix_cache_put", "red_open", "blame_probe_stop", "gh_tally"})
    # READ rows whose body calls one of WRITES, each with why it stays a read (anything else there is an EFFECT row).
    READ_THAT_WRITES = {
        "waiting_state": "makedirs(exist_ok) of its own state directory: idempotent, nothing reads its absence",
        "forge_env": "gh_tally counts gh processes for the budget page; no decision reads the tally",
        "run_sigs": "removes its own unread-cache file it then rebuilds (runsigs.py, the classifier lane's)",
    }

    def test_no_read_row_writes_the_world(self):
        """2026-12-23 (review-agentctl): eight READ rows were functions that write -- revert_deadlines (store
        transitions, an owner escalation), red_targets (red_open), blame_probe_result (kills the probe), gov_capacity
        (capacity.json), await_verdict (take_delivery, sleeps), fix_reaches_red (fix_cache_put), fetch_takes_verdicts
        (artifact downloads), judge_against_baseline (a whole baseline run, through baseline_failures). A READ is not
        digested, so a split calling one twice, or on a path that never called it, kept every digest. Scanned: every
        top-level function of lib/agentctl/*.py a READ row names; direct calls only (judge_against_baseline's run is
        one call down: classified by hand)."""
        defs = {}
        for path in glob.glob(os.path.join(HERE, "..", "lib", "agentctl", "*.py")):
            for node in ast.parse(open(path).read()).body:
                if isinstance(node, ast.FunctionDef):
                    defs[node.name] = node
        self.assertGreater(len(defs), 1000)
        scanned = READ & set(defs)
        self.assertGreater(len(scanned), 100, "a READ row should name a lib/agentctl function")

        def called(node):
            return {c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", "")
                    for c in ast.walk(node) if isinstance(c, ast.Call)}
        writing = {name: sorted(called(defs[name]) & self.WRITES) for name in sorted(scanned)}
        self.assertEqual({n: w for n, w in writing.items() if w and n not in self.READ_THAT_WRITES}, {})
        self.assertEqual(sorted(n for n in self.READ_THAT_WRITES if not writing.get(n)), [], "a stale allowance")
        self.assertIn("judge_against_baseline", EFFECT)



class StaleCaseTest(unittest.TestCase):
    """A case whose fake no longer fits the call is refused, not recorded (2026-12-23: eight goldens pinned only that)."""

    @staticmethod
    def build(case):
        case.fake("read_record", lambda rng, path: rng.randint(0, 9))
        return ()

    def test_a_fake_taking_too_few_arguments_is_refused(self):
        with self.assertRaises(StaleCase):
            digest(A, "stale", self.build, lambda A: lambda: A.read_record("/a", "a default the fake does not take"), n=1)

    def test_any_other_type_error_is_an_outcome(self):
        digest(A, "type", self.build, lambda A: lambda: A.read_record("/a") + "text", n=3)


if __name__ == "__main__":
    unittest.main()
