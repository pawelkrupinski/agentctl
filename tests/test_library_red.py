"""A LIBRARY RED (the owner, 2026-12-21, A1 + A2; movies' red afc0be1f2e12): a crash in the vendored ratchets library is fixed
by a library release and a consumer bump, never by the owner pushing a tag. Its ask is no owner question (A1); the red waits on
the consumer's pin, recorded as the fixing COMMIT, and is re-run by agentctl once the pin contains it (A2)."""
import os, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A  # noqa: E402
from harness import case_context  # noqa: E402
from test_reds import RedsBase  # noqa: E402

PIN = A.Pin("v0.20.0", "15b73e04eb36e6c11ae19d1744dcfd2c68f26f6f")
FIX = "1e9bce5aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
MOVIES = "pawelkrupinski/movies"
ASK = ("the crash is in movies/vendor/ratchets/python/ratchets/families.py: push that branch of the library and tag "
       "v0.25.1")


class LibraryDecisions(unittest.TestCase):
    def test_a_publish_external_ask_naming_a_vendored_library_path_is_a_library_red(self):
        self.assertEqual(A.library_route("publish-external", {}, ASK), "ratchets")
        self.assertEqual(A.library_route("publish-external", {"diagnosis": "crash at vendor/ratchets/python/x.py:3"}, "tag it"), "ratchets")

    def test_any_other_ask_is_no_library_red(self):
        self.assertIsNone(A.library_route("publish-external", {"diagnosis": "a crash in scripts/x.py"}, "post the release notes"))
        self.assertIsNone(A.library_route("vault", {}, ASK))
        self.assertIsNone(A.library_route("publish-external", {}, "see vendor/unknown/x.py"))

    def test_a_library_is_named_in_words_too_never_only_by_its_path(self):
        """2026-12-21, afc0be1f2e12: the fixer wrote "the vendored ratchets library's ExemptionSlackReport" and "main still
        vendors ratchets v0.20.0" -- no `vendor/ratchets/` path -- and the owner was asked."""
        for words in ("the vendored ratchets library's ExemptionSlackReport throws", "main still vendors ratchets v0.20.0",
                      "the shared Ratchets library", "WAITS ON 1e9bce5 (library ratchets)", "vendor/ratchets/VENDORED.tsv"):
            self.assertEqual(A.library_named(words), "ratchets", words)
        for words in ("the vendored test library", "a library fix", "vendor the sources", "ratchets.tsv rows", "scripts/ratchets_lib"):
            self.assertIsNone(A.library_named(words), words)

    def test_a_red_is_a_library_red_by_its_own_record(self):
        d = {"line": "IllegalStateException: couplingExemptionSlack", "diagnosis": "ExemptionSlackReport throws",
             "decision": {"answer": "wait until main's vendor/ratchets/VENDORED.tsv says the fix", "question": "push"}}
        self.assertEqual(A.red_library(d), "ratchets")
        self.assertIsNone(A.red_library({**d, "decision": {}}))
        self.assertEqual(A.red_library({**d, "decision": {}}, "GAVE UP: main still vendors ratchets v0.20.0"), "ratchets")

    def test_with_no_checkout_of_the_library_ancestry_is_read_in_agentctls_mirror_of_it(self):
        """2026-12-21: ci-runner's reconciler has no ~/projects/ratchets, so the pin wait read `the ratchets clone cannot
        compare it` and could never be satisfied. It mirrors the library (fetched only for a commit it lacks)."""
        with tempfile.TemporaryDirectory() as tmp:
            lib = os.path.join(tmp, "ratchets")
            git = lambda *a: subprocess.run(["git", "-C", lib, *a], check=True, capture_output=True, text=True).stdout.strip()
            os.makedirs(lib)
            git("init", "-q", "-b", "main")
            commit = lambda m: (git("commit", "-q", "--allow-empty", "-m", m), git("rev-parse", "HEAD"))[1]
            old, fix = commit("v0.20.0"), commit("the slack fix")
            library = A.Library(os.path.join(tmp, "no-checkout"), lib)  # ci-runner: no checkout; the laptop's: never fetched
            pins = A.GitLibraryPins(os.path.join(tmp, "mirrors"))
            with mock.patch.dict(A.LIBRARIES, {"ratchets": library}):
                self.assertIs(pins.contains("ratchets", fix, old), A.Containment.NOT_CONTAINED)
                new = commit("v0.26.4")  # released after the mirror was made: fetched for the commit it lacks
                self.assertIs(pins.contains("ratchets", fix, new), A.Containment.CONTAINED)
                self.assertIs(pins.contains("ratchets", "9" * 40, new), A.Containment.UNKNOWN)

    def test_the_pin_is_read_from_the_vendored_tsv(self):
        tsv = "# THE SHARED LIBRARY\ntag\tv0.20.0\ncommit\t15b73e04\nLICENSE\tabc\n"
        self.assertEqual(A.parse_pin(tsv), A.Pin("v0.20.0", "15b73e04"))
        self.assertIsNone(A.parse_pin("tag\tv0.20.0\n"))

    def test_a_pin_that_does_not_contain_the_fix_waits_and_says_where_it_stands(self):
        wait = A.pin_wait(MOVIES, "ratchets", PIN, FIX, A.Containment.NOT_CONTAINED)
        self.assertEqual((wait.state, wait.line), (A.PinState.WAITING,
                         "waiting on library pin: movies pins 15b73e0 (v0.20.0), fix 1e9bce5 not yet contained"))

    def test_a_pin_containing_the_fix_is_satisfied_and_one_that_cannot_be_read_waits(self):
        self.assertIs(A.pin_wait(MOVIES, "ratchets", PIN, FIX, A.Containment.CONTAINED).state, A.PinState.SATISFIED)
        self.assertIs(A.pin_wait(MOVIES, "ratchets", None, FIX, A.Containment.UNKNOWN).state, A.PinState.UNREAD)
        self.assertIs(A.pin_wait(MOVIES, "ratchets", PIN, FIX, A.Containment.UNKNOWN).state, A.PinState.UNREAD)  # cannot compare: never satisfied

    def test_an_owner_question_never_names_a_version_nobody_reserved(self):
        self.assertEqual(A.unreserved_versions_cut("tag v0.25.1 and push; v0.26.3 exists"), "tag a new release and push; a new release exists")

    def test_the_brief_names_the_route_not_a_version(self):
        brief = A.library_brief("ratchets", MOVIES)
        self.assertIn("ratchets-bump", brief)
        self.assertNotRegex(brief, r"v\d+\.\d+\.\d+")

    def test_the_verdict_names_the_library_commit_not_a_tag(self):
        v = A.parse_verdict(f"WAITS ON {FIX[:9]} (library ratchets): fix tagged, bump in parity")
        self.assertEqual((v.waits_library, v.waits_on, v.line is not None), (A.WaitsOnLibrary(FIX[:9], "ratchets"), None, True))
        self.assertEqual(A.red_waits_pin_of(f"WAITS ON {FIX[:9]} (library ratchets)"), {"commit": FIX[:9], "library": "ratchets"})
        self.assertIsNone(A.red_waits_pin_of(f"WAITS ON {FIX[:9]} (library nowhere)"))

    def test_in_memory_pins_answer_by_ancestry(self):
        pins = A.InMemoryLibraryPins({(MOVIES, "ratchets"): PIN}, {(FIX, "f" * 40)}, known={FIX, "f" * 40, PIN.commit})
        self.assertIs(pins.contains("ratchets", FIX, "f" * 40), A.Containment.CONTAINED)
        self.assertIs(pins.contains("ratchets", FIX, PIN.commit), A.Containment.NOT_CONTAINED)
        self.assertIs(pins.contains("ratchets", "9" * 40, PIN.commit), A.Containment.UNKNOWN)


FIXTURES = os.path.join(HERE, "fixtures")


class LibraryRedFromItsLog(unittest.TestCase):
    """2026-12-21, run 50786083016 (movies, Coupling exemptions #9): the failing log's own JVM stack frames name the vendored
    library (`at ratchets.bytecode.ExemptionSlackReport$...`) while the fixer's words and the failing line may not."""

    def log(self):
        with open(os.path.join(FIXTURES, "library_red_exemption_slack.log")) as f:
            return f.read().splitlines()

    def test_a_jvm_frame_in_a_vendored_librarys_package_names_the_library(self):
        self.assertEqual(A.log_library(self.log()), "ratchets")

    def test_a_python_traceback_path_under_the_vendor_dir_names_the_library(self):
        tb = ['Traceback (most recent call last):', '  File "/work/movies/vendor/ratchets/python/ratchets/families.py", line 9, in run',
              "KeyError: 'x'"]
        self.assertEqual(A.log_library(tb), "ratchets")

    def test_a_consumers_own_frames_and_unknown_packages_name_no_library(self):
        for lines in (["\tat services.identity.Resolver.take(Resolver.scala:12)"], ["\tat vendorx.lib.Thing.run(Thing.java:3)"],
                      ['  File "/work/movies/scripts/ratchets_lib/x.py", line 1, in f'], ["running (fork) ratchets.bytecode.X --root ."],
                      ["\tat com.other.ratchets.Thing.run(Thing.java:3)"]):
            self.assertIsNone(A.log_library(lines), lines)

    def test_the_key_line_carries_the_library_and_keeps_its_red_key(self):
        line = "java.lang.IllegalStateException: couplingExemptionSlack: the measure rules name no controller-type"
        marked = A.library_marked(line, self.log())
        self.assertEqual(marked, f"{line} (library ratchets)")
        self.assertEqual(A.library_named(marked), "ratchets")
        self.assertEqual(A.red_library({"line": marked}), "ratchets")
        self.assertEqual(A.norm_line(marked), A.norm_line(line))  # the red keeps its identity
        self.assertEqual(A.library_marked(line, ["no frames"]), line)
        self.assertEqual(A.library_marked(marked, self.log()), marked)  # once


class SubmodulePins(unittest.TestCase):
    """A consumer that pins the library as a git SUBMODULE (core, dashboard, ... in ~/.config/ratchets/consumers.tsv) has no
    VENDORED.tsv: its pin is the gitlink of vendor/<library> on origin/main."""

    def consumer(self, tmp):
        env = {**os.environ, "GIT_ALLOW_PROTOCOL": "file"}
        git = lambda cwd, *a: subprocess.run(["git", "-c", "protocol.file.allow=always", "-C", cwd, *a], check=True, capture_output=True, text=True, env=env).stdout.strip()
        lib, repo = os.path.join(tmp, "lib"), os.path.join(tmp, "consumer")
        for d in (lib, repo):
            os.makedirs(d)
            git(d, "init", "-q", "-b", "main")
            git(d, "config", "user.email", "t@t")
            git(d, "config", "user.name", "t")
        git(lib, "commit", "-q", "--allow-empty", "-m", "release")
        pinned = git(lib, "rev-parse", "HEAD")
        git(repo, "submodule", "add", "-q", lib, "vendor/ratchets")
        git(repo, "commit", "-q", "-m", "pin")
        git(repo, "remote", "add", "origin", repo)
        git(repo, "fetch", "-q", "origin", "main")
        return repo, pinned

    def test_the_gitlink_of_the_vendor_dir_is_the_pin(self):
        self.assertEqual(A.pin_of_tree("160000 commit 15b73e04eb36e6c11ae19d1744dcfd2c68f26f6f\tvendor/ratchets\n"),
                         A.Pin("submodule", "15b73e04eb36e6c11ae19d1744dcfd2c68f26f6f"))
        self.assertIsNone(A.pin_of_tree("040000 tree 15b73e04eb36e6c11ae19d1744dcfd2c68f26f6f\tvendor/ratchets\n"))
        self.assertIsNone(A.pin_of_tree(""))

    def test_git_pins_reads_a_submodule_pin_from_the_consumers_origin_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, pinned = self.consumer(tmp)
            with mock.patch.object(A, "red_repo_clone", return_value=repo), mock.patch.object(A, "fetch_main", return_value=(True, "")), \
                    mock.patch.object(A, "remote", return_value="origin"):
                self.assertEqual(A.GitLibraryPins(os.path.join(tmp, "m")).pin(MOVIES, "ratchets"), A.Pin("submodule", pinned))


class LibraryRedFlow(RedsBase):
    def red(self):
        self.tick()
        return self.only()

    def test_a_publish_external_ask_for_a_library_red_goes_back_to_its_fixer_not_the_owner(self):
        it = self.red()
        A.red_decision_block(self.st, it, {}, f"[publish-external] {ASK}", self.t[0])
        it = self.only()
        self.assertEqual((it["state"], it["data"].get("ask"), it["data"].get("block")), ("offered", None, None))
        self.assertIn("ratchets-bump", it["data"]["diagnosis"])
        self.assertIsNone(A.red_block_of(it, self.st))

    def test_a_publish_external_ask_with_no_library_still_asks_and_names_no_version(self):
        it = self.red()
        A.red_decision_block(self.st, it, {}, "[publish-external] post the v9.9.9 notes", self.t[0])
        it = self.only()
        self.assertEqual(it["state"], "blocked-external")
        self.assertNotIn("v9.9.9", A.red_block_of(it, self.st)["meta"]["text"])

    def park(self, fix):
        it = self.red()
        self.st.transition("red", it["id"], "fix-pending", it["version"], data={"fix": fix}, event={"cause": "agent"})
        return self.only()

    def step(self, it, pins, dispatched):
        def dispatch(o_r, repo, workflow, sha, run_id, now):
            dispatched.append((workflow, sha))
            return f"dispatched {workflow} on main"
        return A.red_waits_pin_step(self.st, it, it["data"]["fix"], A.RED_PRIMARY, self.r.path, self.t[0], pins=pins, dispatch=dispatch)

    def test_a_red_waiting_on_the_pin_says_so_quietly_and_asks_nobody(self):
        it = self.park(A.waits_pin_fix({"commit": FIX, "library": "ratchets"}, self.t[0]))
        pins = A.InMemoryLibraryPins({(A.RED_PRIMARY, "ratchets"): PIN}, set(), known={FIX, PIN.commit})
        dispatched = []
        self.assertEqual(self.step(it, pins, dispatched), [])
        it = self.only()
        self.assertEqual((it["state"], dispatched, it["data"].get("ask")), ("fix-pending", [], None))
        self.assertIn(f"movies pins 15b73e0 (v0.20.0), fix {FIX[:7]} not yet contained", it["data"]["fix"]["said"])
        self.assertEqual(it["data"]["fix"]["commit"], FIX)  # the commit, never a tag name
        self.assertIn("waiting on library pin", A.red_view_state(self.st, it)[0])
        self.assertTrue(A.red_fix_held(it, self.t[0], store=self.st, runs=case_context().runs, link_reads=case_context().caches.link_reads, looks=case_context().caches.main_looks))

    def test_a_pin_that_contains_the_fix_re_runs_the_failing_workflow_and_waits_for_its_verdict(self):
        it = self.park(A.waits_pin_fix({"commit": FIX, "library": "ratchets"}, self.t[0]))
        newer = "f" * 40
        pins = A.InMemoryLibraryPins({(A.RED_PRIMARY, "ratchets"): A.Pin("v0.26.3", newer)}, {(FIX, newer)}, known={FIX, newer})
        dispatched = []
        out = self.step(it, pins, dispatched)
        it = self.only()
        self.assertEqual((len(dispatched), it["state"], it["data"]["fix"]["status"]), (1, "fix-pending", "verify"))
        self.assertEqual(dispatched[0][1], FIX)
        self.assertIn("library pin reached", out[0])

    def test_a_pin_wait_unread_for_the_bound_goes_back_to_its_fixer_saying_why_never_the_owner(self):
        it = self.park(A.waits_pin_fix({"commit": FIX, "library": "ratchets"}, self.t[0]))
        pins = A.InMemoryLibraryPins({(A.RED_PRIMARY, "ratchets"): PIN}, set(), known={FIX})  # the pin's commit unknown
        self.assertEqual(self.step(it, pins, []), [])
        it = self.only()
        self.assertEqual((it["state"], it["data"]["fix"]["unread_since"]), ("fix-pending", self.t[0]))
        self.t[0] += A.PIN_UNREAD_BOUND
        out = self.step(it, pins, [])
        it = self.only()
        self.assertEqual((it["state"], it["data"].get("fix"), it["data"].get("ask")), ("offered", None, None), out)
        self.assertIn("cannot compare it) for 6 h", it["data"]["diagnosis"])

    def test_the_tick_follows_a_waits_pin_red_through_fix_pending(self):
        it = self.park(A.waits_pin_fix({"commit": FIX, "library": "ratchets"}, self.t[0]))
        pins = A.InMemoryLibraryPins({(A.RED_PRIMARY, "ratchets"): PIN}, set(), known={FIX, PIN.commit})
        facts = {"entries": [], "landed": [], "repo": self.r.path}
        out = A.FixPending(self.st, it, it["data"]["fix"], False, None, {}, facts, self.r.path, A.RED_PRIMARY, self.t[0],
                           inbox=case_context().inbox, runs=case_context().runs, pins=pins, looks=case_context().caches.main_looks).run()
        self.assertEqual((out, self.only()["state"]), ([], "fix-pending"))
        with mock.patch.object(A, "red_verify_dispatch", lambda *a, **k: "dispatched Main on main"):
            pins.pins[(A.RED_PRIMARY, "ratchets")] = A.Pin("v0.26.3", "e" * 40)
            pins.ancestry.add((FIX, "e" * 40))
            pins.known.add("e" * 40)
            it = self.only()
            A.FixPending(self.st, it, it["data"]["fix"], False, None, {}, facts, self.r.path, A.RED_PRIMARY, self.t[0],
                         inbox=case_context().inbox, runs=case_context().runs, pins=pins, looks=case_context().caches.main_looks).run()
        self.assertEqual(self.only()["data"]["fix"]["status"], "verify")


if __name__ == "__main__":
    unittest.main()
