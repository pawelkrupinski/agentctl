"""GENERATED FILES ARE NO OVERLAP (waiting.py; 2026-11-19 ~06:05Z: six movies changes, each editing
test/resources/coupling-baseline.tsv, each held behind the one queued before it -- every coupling or complexity lane
landed one at a time). A repo's registered generated files (red-repos.json `generated`: {paths, regen}) never hold a
queued change behind another, never keep two changes out of one backlog batch, and a conflict in one -- a rebase, a
batch's assembly -- is resolved: its rows merged three-way, else the repo's own regen command run over the combined
tree; the commit keeps its message and trailers. A failed resolution leaves the member out (batch_alone `regen`),
held as before. A real source both change still holds."""
import json, os, sys, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_agentctl import A, sh, approved, put_change  # noqa: E402
from harness import case_check_entry, case_tick  # noqa: E402
from fake_clock import FakeClock, on_clock  # noqa: E402
import test_backlog_batch  # noqa: E402

BASELINE = "test/resources/coupling-baseline.tsv"
REFS = "test/resources/coupling-fanout-refs.tsv"  # a SET table: `<class><TAB><target>` a line, a class on many lines
REFS_LINES = "A\tmodels.X\nA\tmodels.Y\nA\ttools.Z\nB\tmodels.X\n"
HEADER = "# THE COUPLING BASELINE\n# kind<TAB>key<TAB>value\n"


def table(rows):
    return HEADER + "".join(f"{k}\t{v}\n" for k, v in rows)


ROWS = [("limit\tfanout", 9), ("ce\tmodels", 3), ("ce\tservices", 7), ("ce\ttools", 2), ("fanout\tA", 12),
        ("fanout\tB", 11)]


class RowsMergeTest(unittest.TestCase):
    def test_disjoint_rows_merge_even_when_adjacent(self):
        base = table(ROWS)
        ours = base.replace("ce\tservices\t7", "ce\tservices\t6")
        theirs = base.replace("ce\ttools\t2", "ce\ttools\t1").replace("fanout\tB\t11\n", "")
        self.assertEqual(A.rows_merge(base, ours, theirs),
                         base.replace("ce\tservices\t7", "ce\tservices\t6").replace("ce\ttools\t2", "ce\ttools\t1")
                         .replace("fanout\tB\t11\n", ""))

    def test_a_row_added_on_their_side_follows_the_row_it_follows_there(self):
        base = table(ROWS)
        theirs = base.replace("ce\tmodels\t3\n", "ce\tmodels\t3\nce\tsettings\t4\n")
        ours = base + "fanout\tC\t10\n"
        self.assertEqual(A.rows_merge(base, ours, theirs), theirs + "fanout\tC\t10\n")

    def test_one_row_both_sides_changed_differently_is_no_merge(self):
        base = table(ROWS)
        self.assertIsNone(A.rows_merge(base, base.replace("fanout\tA\t12", "fanout\tA\t13"),
                                       base.replace("fanout\tA\t12", "fanout\tA\t10")))
        same = base.replace("fanout\tA\t12", "fanout\tA\t10")
        self.assertEqual(A.rows_merge(base, same, same), same, "the same value on both sides is no conflict")

    def test_a_header_both_sides_changed_or_a_repeated_key_is_no_merge(self):
        base = table(ROWS)
        self.assertIsNone(A.rows_merge(base, "# ours\n" + base, "# theirs\n" + base))
        self.assertIsNone(A.rows_merge(base, base + "ce\tmodels\t4\n", base))

    def test_a_set_table_merges_line_by_line(self):
        """coupling-fanout-refs.tsv (2026-11-19, lane F2b's bounce): a class on many lines, no value column -- each
        line is its own row, present or not; a line one side removed is gone, one either side added is kept."""
        ours = REFS_LINES.replace("A\tmodels.Y\n", "")  # main: A no longer uses Y
        theirs = REFS_LINES.replace("A\tmodels.Y\n", "A\tmodels.Y\nA\tmodels.W\n").replace("B\tmodels.X\n", "")
        self.assertEqual(A.rows_merge(REFS_LINES, ours, theirs), "A\tmodels.X\nA\tmodels.W\nA\ttools.Z\n")

    def test_prefer_ours_takes_our_value_for_a_row_both_sides_changed(self):
        """The server role runs no regen command: a row both sides changed differently provisionally keeps OUR side's
        (main's) value -- the checks' ratchet then measures the combined tree -- while every other row merges."""
        base = table(ROWS)
        ours = base.replace("fanout\tA\t12", "fanout\tA\t15")
        theirs = base.replace("fanout\tA\t12", "fanout\tA\t10").replace("ce\ttools\t2", "ce\ttools\t1")
        self.assertIsNone(A.rows_merge(base, ours, theirs))
        self.assertEqual(A.rows_merge(base, ours, theirs, prefer_ours=True),
                         base.replace("fanout\tA\t12", "fanout\tA\t15").replace("ce\ttools\t2", "ce\ttools\t1"))


class RegistryTest(unittest.TestCase):
    def test_a_generated_entry_needs_its_paths_and_regen_command(self):
        ok = A.red_repos_parse({"repos": [{"repo": "o/r", "gate": [["Main", "main.yml"]], "generated": [
            {"paths": [BASELINE], "regen": "scripts/coupling-report --update", "timeout": 600}]}]})
        conf = next(c for c in ok if c["repo"] == "o/r")
        self.assertEqual(conf["generated"], [{"paths": [BASELINE], "regen": ["scripts/coupling-report", "--update"],
                                              "timeout": 600}])
        rows_only = A.red_repos_parse({"repos": [{"repo": "o/r", "gate": [["Main", "main.yml"]], "generated": [
            {"paths": [BASELINE]}]}]})
        self.assertEqual(next(c for c in rows_only if c["repo"] == "o/r")["generated"],
                         [{"paths": [BASELINE], "regen": None, "timeout": None}], "a hand-written table: rows only")
        for bad in ({"paths": [BASELINE], "regen": ""}, {"regen": "x"}, {"paths": ["/abs"], "regen": "x"},
                    {"paths": [BASELINE], "regen": "x", "timeout": 0}):
            with self.assertRaises(ValueError, msg=bad):
                A.red_repos_parse({"repos": [{"repo": "o/r", "gate": [["Main", "main.yml"]], "generated": [bad]}]})

    def test_movies_registers_its_baselines_and_the_fanout_refs(self):
        with open(os.path.join(os.path.dirname(HERE), "red-repos.json")) as f:
            movies = next(c for c in A.red_repos_parse(json.load(f)) if c["repo"] == "pawelkrupinski/movies")
        paths = {p: (next(x for x in ("e2e/testOnly services.movies.FilmScheduleEndToEndSpec",
                                      "web/PageTest/testOnly views.PageSnapshotSpec") if x in " ".join(g["regen"]))
                     if g.get("merge") == "regen" else g["regen"]) for g in movies["generated"] for p in g["paths"]}
        derived = {p: g.get("block") for g in movies["generated"] if g.get("merge") == "derived" for p in g["paths"]}
        self.assertEqual(paths, {
            "test/resources/coupling-baseline.tsv": ["scripts/coupling-report", "--update"],
            "test/resources/coupling-fanout-refs.tsv": ["scripts/coupling-report", "--update"],
            # its class verdicts (2026-12-03: two lanes recording them held each other as a source)
            "test/resources/coupling-collaborators.tsv": ["scripts/coupling-report", "--update"],
            # every baseline `scripts/quality-report --update` writes (its header; quality_ratchet.py RATCHETS) -- 2026-12-14:
            # the JSON lanes each recording scala-hand-json-baseline.tsv's falls queued one behind another, ~5 times a day
            **{f"test/resources/{n}-baseline.tsv": ["scripts/quality-report", "--update"]
               for n in ("complexity", "length", "duplication", "test-duplication", "scala-mixed", "scala-safety",
                         "scala-typed-ids", "scala-hand-json", "scala-construction", "scala-family", "scala-ports")},
            # every other baseline a movies `--update` writes (2026-12-02: scala-mixed's lanes queued one behind another)
            "test/resources/synchronized-baseline.tsv": ["scripts/nosync-report", "--update"],
            "test/resources/design-baseline.tsv": ["python3", "scripts/design-rules/design_check.py", "update"],
            "test/resources/shell-baseline.tsv": ["python3", "scripts/design-rules/shell_gate.py", "update"],
            **{f"test/resources/{n}-quality-baseline.tsv": ["scripts/mobile-quality-report", "--update"]
               for n in ("swift", "kotlin")},
            **{f"test/resources/{n}-quality-baseline.tsv": ["scripts/config-quality-report", "--update"]
               for n in ("nix", "terraform", "twirl")},
            # the JS/TS quality ratchet (2026-11-21): one baseline, regenerated by its own measure
            "test/resources/js-quality-baseline.tsv": ["scripts/js-quality-report", "--update"],
            # the Python quality ratchet's baseline (2026-11-23: the shell-to-Python lanes each move its rows)
            "test/resources/py-quality-baseline.tsv": ["scripts/py-quality-report", "--update"],
            # a measured baseline (a JVM's allocations): merged by rows only
            "test/resources/identity-boot-cost-baseline.tsv": None,
            # DERIVED FILES (2026-11-23): regenerated over the combined tree, never merged by lines
            "docs/tools.md": ["python3", "scripts/tool_catalogue.py"],
            ".github/convergence-paths.txt": ["python3", "scripts/ci/convergence_paths.py", "--write"],
            # SNAPSHOTS (2026-11-21): regenerated, never merged (`merge: regen`)
            **{f"test/resources/fixtures/08-06-2026/{n}": "e2e/testOnly services.movies.FilmScheduleEndToEndSpec"
               for n in ("expected-schedules.txt", "read-model-snapshot.json", "read-model-snapshot.inputs.sha256",
                         "read-model-derivation-rows.jsonl", "read-model-derivation-hashes.tsv")},
            **{f"test/resources/fixtures/08-06-2026/expected-{n}.html": "web/PageTest/testOnly views.PageSnapshotSpec"
               for n in ("index", "warszawa-index", "wroclaw-index")},
            # BATCHED CHECKS (2026-11-20): the hand-written tables, merged row by row with no regen command
            **{p: None for p in ("test/resources/coupling-exemptions.tsv", "test/resources/coupling-layers.tsv",
                                 "test/resources/fixtures/identity-judgements.tsv",
                                 "test/resources/fixtures/identity-unmatched/expected-matches.tsv",
                                 "scripts/tool-catalogue/migration-classes.tsv")}})
        self.assertEqual(derived, {"docs/tools.md": None,
                                   ".github/convergence-paths.txt": ["# BEGIN GENERATED", "# END GENERATED"]})
        # ONLY A VOIDED CHECK HOLDS (2026-11-25), narrowed 2026-12-03 ("1 yes"): only the snapshots (regenerated by a
        # test run), the measured boot-cost table and the hand-written tables are order-sensitive; every baseline
        # `--update` writes merges by rows or regenerates at the push, so it holds nothing; nor do the derived pages
        # and the catalogue's table
        self.assertEqual(sorted(p for g in movies["generated"] if g.get("order_sensitive") for p in g["paths"]),
                         sorted(["test/resources/coupling-exemptions.tsv", "test/resources/coupling-layers.tsv",
                                 "test/resources/fixtures/identity-judgements.tsv",
                                 "test/resources/fixtures/identity-unmatched/expected-matches.tsv",
                                 "test/resources/identity-boot-cost-baseline.tsv"]
                                + [f"test/resources/fixtures/08-06-2026/{n}" for n in (
                                    "expected-schedules.txt", "read-model-snapshot.json",
                                    "read-model-snapshot.inputs.sha256", "read-model-derivation-rows.jsonl",
                                    "read-model-derivation-hashes.tsv", "expected-index.html",
                                    "expected-warszawa-index.html", "expected-wroclaw-index.html")]))


# the repo's regen command: writes the baseline the way the repo's own tool would, from the combined tree (its row
# `fanout\tA` counts the lines of web/src/main/A.scala), and logs that it ran
REGEN = """#!/bin/sh
echo ran >> "{log}"
[ -f FAIL_REGEN ] && {{ echo "sbt couplingReport failed" >&2; exit 2; }}
n=$(wc -l < web/src/main/A.scala | tr -d ' ')
sed "s/^fanout\tA\t.*/fanout\tA\t$n/" {path} > {path}.tmp && mv {path}.tmp {path}
"""


class GeneratedQueueHelpers:
    """What the queue scenarios share: a change editing the baseline's rows, the batch driven as on a role, the regen
    command's runs and the baseline on main."""
    baseline = BASELINE

    def register_generated(self, entries):
        """The queue's generated-file registry for the simulated repo: `entries` as red-repos.json's `generated`."""
        repos = os.path.join(self.tmp.name, "red-repos.json")
        with open(repos, "w") as f:
            json.dump({"repos": [{"repo": A.slug(self.r.path), "gate": [["Main", "main.yml"]], "generated": entries}]}, f)
        self.saved_repos = os.environ.get("AGENTCTL_RED_REPOS")
        os.environ["AGENTCTL_RED_REPOS"] = repos
        for c in A.PROCESS_CACHES:
            c.clear()

    def tearDown(self):
        if self.saved_repos is None:
            os.environ.pop("AGENTCTL_RED_REPOS", None)
        else:
            os.environ["AGENTCTL_RED_REPOS"] = self.saved_repos
        super().tearDown()

    def change(self, name, rows=None, files=(), msg=None):
        """A change of its own worktree: the baseline's rows edited ({key: value}), and files written."""
        wt = self.r.worktree(f"wt-{name}", branch=name)
        if rows:
            with open(os.path.join(wt, self.baseline)) as f:
                text = f.read()
            for k, v in rows.items():  # a value None drops the row (a fall to zero)
                text = "".join(("" if v is None else f"{k}\t{v}\n") if line.rsplit("\t", 1)[0] == k else line
                               for line in text.splitlines(True))
            self.r.write(self.baseline, text, at=wt)
        for path, text in dict(files).items():
            self.r.write(path, text, at=wt)
        self.r.commit(msg or f"{name}: its change", at=wt)
        return self.queued(wt)[0]

    def hold_of(self, eid):
        return (A.process_store(A.epoch_now).item("change", eid)["data"] or {}).get("hold") or {}

    def in_flight(self, eid):
        """The change's check under way (its executor taken: checking)."""
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.started, [eid])
        A.set_change(A.CurrentStore(A.process_store, A.epoch_now), self.d, self.entry(eid), "checking", cause="agent")

    def land_in_sequence(self, older, younger):
        """Both checked on the main the older has not reached yet, the older pushed, the younger's push finding main
        moved: its new round runs and it lands."""
        case_check_entry(self.r.path, older, *on_clock(self.clock))
        case_check_entry(self.r.path, younger, *on_clock(self.clock))
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        for _ in range(4):
            if self.entry(younger)["status"] == "queued":
                case_check_entry(self.r.path, younger, *on_clock(self.clock))
            case_tick(self.r.path, self.d, *on_clock(A.Clock()))
            if A.entry_final(self.entry(younger)["status"]):
                break
        self.assertEqual([self.entry(x)["status"] for x in (older, younger)], ["landed", "landed"])

    def drive_as(self, role):
        """The batch driven to rest as on `role`'s host (regen_here: the laptop's sync role runs regen commands, the
        server's -- the tests' default -- none)."""
        saved = A.regen_here
        A.regen_here = lambda: role == "sync"
        try:
            return self.drive()
        finally:
            A.regen_here = saved

    def regen_runs(self):
        return len(open(self.regen_log).read().split()) if os.path.exists(self.regen_log) else 0

    def baseline_on_main(self):
        return sh(self.r.root, "git", "--git-dir", self.r.bare, "show", f"main:{self.baseline}") + "\n"


class GeneratedQueueTest(GeneratedQueueHelpers, test_backlog_batch.BacklogBatchTest):
    def setUp(self):
        super().setUp()
        self.regen_log = os.path.join(self.tmp.name, "regen-ran")
        self.r.write("scripts/regen", REGEN.format(log=self.regen_log, path=BASELINE))
        os.chmod(os.path.join(self.r.path, "scripts/regen"), 0o755)
        self.r.write(BASELINE, table(ROWS))
        self.r.write(REFS, REFS_LINES)
        self.r.write("web/src/main/A.scala", "a\n")
        self.r.write("worker/src/fixtures/scala/tools/TestWiring.scala", "".join(f"wire {i}\n" for i in range(10)))
        self.r.commit("the baseline, its regen command, the test wiring")
        self.r.push()
        with open(os.path.join(os.path.dirname(HERE), "red-repos.json")) as f:  # movies' own coupling entry
            real = next(c for c in A.red_repos_parse(json.load(f)) if c["repo"] == "pawelkrupinski/movies")
        entry = next(g for g in real["generated"] if BASELINE in g["paths"])
        self.register_generated([{**entry, "paths": [BASELINE, REFS], "regen": "scripts/regen"}])
        self.answered = {}

    # ------------------------------------------------------------------------------------------- the overlap hold
    def test_a_change_sharing_only_the_baseline_with_one_in_flight_is_not_held(self):
        eo = self.change("older", {"ce\tservices": 6}, {"identity/src/main/I.scala": "i\n"})
        ey = self.change("younger", {"ce\ttools": 1}, {"identity/src/main/J.scala": "j\n"})
        did = case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.started, [], f"both wait for the backlog batch, none for the other: {did}")
        self.assertEqual([x for x in self.inbox() if "CONFLICTS" in json.dumps(x)], [], "no conflict to tell")
        hold = (A.process_store(A.epoch_now).item("change", ey)["data"] or {}).get("hold") or {}
        self.assertEqual(hold.get("kind"), "backlog-batch", "not held behind the older (`land status` says so)")

    def test_a_change_sharing_only_the_baseline_with_a_check_truly_in_flight_is_checked_now(self):
        """2026-12-03 ("1 yes"): the baseline was order-sensitive, so the younger waited for the older's whole check
        (the live last 24 h: 37 h queued on overlap-hold). Now it is checked beside it, and both rows reach main."""
        eo = self.change("older", {"ce\tservices": 6}, {"identity/src/main/I.scala": "i\n"})
        self.in_flight(eo)
        ey = self.change("younger", {"ce\ttools": 1}, {"identity/src/main/J.scala": "j\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertIn(ey, self.started, f"checked now, beside the older: {self.hold_of(ey)}")
        self.land_in_sequence(eo, ey)
        self.assertIn("ce\tservices\t6\nce\ttools\t1\n", self.baseline_on_main(), "both rows, merged at the push")

    def test_one_row_both_change_with_a_check_in_flight_is_regenerated_at_the_push_not_lost(self):
        eo = self.change("older", {"fanout\tA": 13}, {"web/src/main/A.scala": "a\na2\n"})
        self.in_flight(eo)
        ey = self.change("younger", {"fanout\tA": 14}, {"worker/src/main/C.scala": "c\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertIn(ey, self.started, f"checked now: {self.hold_of(ey)}")
        saved = A.regen_here
        A.regen_here = lambda: True  # the laptop's sync role: regen commands run
        self.addCleanup(setattr, A, "regen_here", saved)
        self.land_in_sequence(eo, ey)
        self.assertEqual(self.regen_runs(), 1, "regenerated over the combined tree, once")
        self.assertIn("fanout\tA\t2\n", self.baseline_on_main(), "the combined tree's measure, neither side's row")

    def test_a_source_shared_with_a_check_in_flight_still_holds_beside_the_baseline(self):
        wiring = "worker/src/fixtures/scala/tools/TestWiring.scala"
        eo = self.change("older", {"ce\tservices": 6}, {wiring: "o\n"})
        self.in_flight(eo)
        ey = self.change("younger", {"ce\ttools": 1}, {wiring: "y\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertNotIn(ey, self.started)
        hold = self.hold_of(ey)
        self.assertEqual((hold["kind"], hold["files"]), ("overlap", [wiring]), "the source alone, never the baseline")

    def test_a_snapshot_shared_with_a_check_in_flight_still_holds(self):
        snap = "test/resources/fixtures/08-06-2026/expected-schedules.txt"
        self.register_generated([{"paths": [snap], "merge": "regen", "regen": "scripts/regen", "order_sensitive": True}])
        eo = self.change("older", files={snap: "o\n"})
        self.in_flight(eo)
        ey = self.change("younger", files={snap: "y\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertNotIn(ey, self.started)
        self.assertEqual(self.hold_of(ey).get("files"), [snap])

    def test_a_real_source_both_change_still_holds(self):
        eo = self.change("older", {"ce\tservices": 6}, {"identity/src/main/I.scala": "i\n",
                                                        "worker/src/fixtures/scala/tools/TestWiring.scala": "o\n"})
        ey = self.change("younger", {"ce\ttools": 1}, {"identity/src/main/J.scala": "j\n",
                                                       "worker/src/fixtures/scala/tools/TestWiring.scala": "y\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.started, [eo], "the younger waits for the older")
        hold = A.process_store(A.epoch_now).item("change", ey)["data"]["hold"]
        self.assertEqual((hold["kind"], hold["blocker"], hold["files"]),
                         ("overlap", eo, ["worker/src/fixtures/scala/tools/TestWiring.scala"]),
                         "held for the source alone, never the baseline")

    def test_a_landed_blocker_releases_the_changes_held_behind_it_in_the_same_step(self):
        """2026-12-03: http-tick-now (07:05Z) and web-leftovers (06:14Z) went on saying `held: its check waits for X
        (checking)` after X landed, until a later tick's lap called the hold stuck (`its blocking change X is landed`)
        -- and W1, reading between the two, filed it. The move that lands a change releases every hold naming it."""
        wiring = "worker/src/fixtures/scala/tools/TestWiring.scala"
        eo = self.change("older", {"ce\tservices": 6}, {wiring: "o\n"})
        ey = self.change("younger", {"ce\ttools": 1}, {wiring: "y\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual((self.hold_of(ey).get("kind"), self.hold_of(ey).get("blocker")), ("overlap", eo))
        st = A.CurrentStore(A.process_store, A.epoch_now)
        A.set_change(st, self.d, self.entry(eo), "landed", cause="landed")
        hold = self.hold_of(ey)
        self.assertEqual((hold.get("kind"), hold.get("blocker")), ("released", None), "released by the landing itself")
        self.assertIsNone(A.change_hold_stuck(st, hold, st.item("change", ey), A.epoch_now()), "no stuck hold for W1")

    # ------------------------------------------------------------------------------------------- the batch
    def test_adjacent_rows_conflict_in_git_and_merge_in_the_backlog_batch(self):
        ea = self.change("a", {"ce\tservices": 6}, {"web/src/main/B.scala": "b\n"},
                         msg="a: cut a dependency\n\nCoupling: the seam belongs here")
        eb = self.change("b", {"ce\ttools": 1}, {"worker/src/main/C.scala": "c\n"})
        self.assertTrue(A.pair_conflict(self.r.path, self.entry(ea), self.entry(eb)), "git alone conflicts here")
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.started, [], "both wait for the backlog batch")
        self.drive()
        self.assertEqual([self.entry(x)["status"] for x in (ea, eb)], ["landed", "landed"])
        self.assertEqual(len(self.calls_of("--range")), 1, "checked as one tree")
        self.assertIn("ce\tservices\t6\nce\ttools\t1\n", self.baseline_on_main(), "both rows, merged")
        self.assertEqual(self.regen_runs(), 0, "disjoint rows need no regen command")
        log = sh(self.r.root, "git", "--git-dir", self.r.bare, "log", "--format=%s|%(trailers:key=Coupling,valueonly)",
                 "-2", "main").splitlines()
        self.assertEqual(sorted(log), ["a: cut a dependency|the seam belongs here", "b: its change|"],
                         "each member's own commit, its trailer kept")

    def test_one_row_both_change_is_regenerated_over_the_combined_tree(self):
        ea = self.change("a", {"fanout\tA": 13}, {"web/src/main/A.scala": "a\na2\n"})
        eb = self.change("b", {"fanout\tA": 14}, {"worker/src/main/C.scala": "c\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.drive_as("sync")
        self.assertEqual([self.entry(x)["status"] for x in (ea, eb)], ["landed", "landed"])
        self.assertEqual(self.regen_runs(), 1, "the repo's regen command, once")
        self.assertIn("fanout\tA\t2\n", self.baseline_on_main(), "the value measured over the combined tree")

    def test_a_failed_regeneration_leaves_the_member_out_and_holds_it_as_before(self):
        ea = self.change("a", {"fanout\tA": 13}, {"web/src/main/A.scala": "a\na2\n", "FAIL_REGEN": "x\n"})
        eb = self.change("b", {"fanout\tA": 14}, {"worker/src/main/C.scala": "c\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.drive_as("sync")
        b = self.entry(eb)
        self.assertEqual(b["batch_alone"], "regen")
        log = open(os.path.join(self.d, "processor.log")).read()
        self.assertIn("generated: a row both sides changed, and `scripts/regen` exited 2: sbt couplingReport failed",
                      log)
        self.assertEqual(self.entry(ea)["status"], "queued", "the batch is gone: a is checked alone")
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.started, [ea], "b waits behind a, as before")
        self.assertEqual(A.process_store(A.epoch_now).item("change", eb)["data"]["hold"]["files"], [BASELINE])

    def test_the_server_role_runs_no_regen_command_and_keeps_mains_row_for_the_checks_to_judge(self):
        """ci-runner's reconciler has no JVM: a same-row conflict there takes the side already in the tree, never
        minutes in a tick, and the batch's checks (the ratchet over the combined tree) judge it."""
        ea = self.change("a", {"fanout\tA": 13}, {"web/src/main/A.scala": "a\na2\n"})
        eb = self.change("b", {"fanout\tA": 14}, {"worker/src/main/C.scala": "c\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.drive_as("server")
        self.assertEqual(self.regen_runs(), 0)
        self.assertEqual([self.entry(x)["status"] for x in (ea, eb)], ["landed", "landed"])
        self.assertIn("fanout\tA\t13\n", self.baseline_on_main(), "a's row, already in the tree b was picked onto")
        self.assertIn("kept the tree's row", open(os.path.join(self.d, "processor.log")).read())

    # ------------------------------------------------------------------------------------------- the push's rebase
    def test_main_moving_by_a_generated_conflict_is_a_new_round_never_a_rejection(self):
        ey = self.change("younger", {"ce\ttools": 1}, {"identity/src/main/J.scala": "j\n"})
        case_check_entry(self.r.path, ey, *on_clock(self.clock))
        self.assertEqual(self.entry(ey)["status"], "checked")
        other = self.r.worktree("wt-other", branch="other")  # lands meanwhile, on the next row
        with open(os.path.join(other, BASELINE)) as f:
            text = f.read()
        self.r.write(BASELINE, text.replace("ce\tservices\t7", "ce\tservices\t5"), at=other)
        self.r.commit("other: a row next to it", at=other)
        self.r.push(at=other)
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        e = self.entry(ey)
        self.assertEqual((e["status"], e.get("verify")), ("queued", True), "a new round, not NOT LANDED")
        case_check_entry(self.r.path, ey, *on_clock(self.clock))
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.entry(ey)["status"], "landed")
        self.assertIn("ce\tservices\t5\nce\ttools\t1\n", self.baseline_on_main())


    # ------------------------------------------------------------------------------------------- main moved since QUEUED
    def test_f2b_replayed_main_remeasured_the_baseline_and_its_refs_and_the_change_still_applies(self):
        """2026-11-19 06:58Z, lane F2b (20261119-065741-movies-phase3-f2b-5c34a7): queued on 7db1859b8, main moved to
        2cfa0ee95 by c3922ba26, which re-measured coupling-baseline.tsv (the rows F2b's own baseline commit changed,
        differently) and coupling-fanout-refs.tsv (lines next to F2b's). Its third commit's pick conflicted in both;
        the refs file was not registered and its rows repeat a class, the baseline's same rows needed a regen the
        server role cannot run: NOT LANDED, a rebase by hand, a new place at the back of the queue. Now both are
        resolved in the check tree and the change is checked where it stood."""
        wt = self.r.worktree("wt-f2b", branch="f2b")
        self.r.write("web/src/main/D.scala", "d\n", at=wt)
        self.r.commit("f2b: the debug page becomes its own controller", at=wt)
        with open(os.path.join(wt, BASELINE)) as f:
            text = f.read()
        self.r.write(BASELINE, text.replace("fanout\tA\t12", "fanout\tA\t10"), at=wt)
        self.r.write(REFS, REFS_LINES.replace("A\tmodels.Y\n", ""), at=wt)
        self.r.commit("f2b: record the falls", at=wt)
        eid = self.queued(wt)[0]
        main = self.r.worktree("wt-remeasure", branch="remeasure")  # c3922ba26: the measurement changes under it
        self.r.write(BASELINE, text.replace("fanout\tA\t12", "fanout\tA\t15"), at=main)
        self.r.write(REFS, REFS_LINES.replace("A\tmodels.Y\n", "A\tmodels.Y\nA\tmodels.V\n"), at=main)
        self.r.commit("Coupling: a file's imports are charged to the classes using them\n\nCoupling: a measurement fix",
                      at=main)
        self.r.push(at=main)
        case_check_entry(self.r.path, eid, *on_clock(self.clock))
        e = self.entry(eid)
        self.assertEqual(e["status"], "checked", e.get("why"))
        tip_file = lambda path: sh(self.r.path, "git", "show", f"{e['tip']}:{path}") + "\n"
        self.assertIn("fanout\tA\t15\n", tip_file(BASELINE), "main's re-measured row, for the ratchet to judge")
        self.assertEqual(tip_file(REFS), "A\tmodels.X\nA\tmodels.V\nA\ttools.Z\nB\tmodels.X\n", "both sides' lines")
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.entry(eid)["status"], "landed")

    def test_a_change_failing_its_checks_over_mains_rows_is_told_to_regenerate(self):
        wt = self.r.worktree("wt-rise", branch="rise")
        with open(os.path.join(wt, BASELINE)) as f:
            text = f.read()
        self.r.write(BASELINE, text.replace("fanout\tA\t12", "fanout\tA\t13"), at=wt)
        self.r.write("web/src/main/BROKEN.scala", "the ratchet measures a rise\n", at=wt)
        self.r.commit("rise: a dependency\n\nCoupling: needed", at=wt)
        eid = self.queued(wt)[0]
        main = self.r.worktree("wt-remeasure", branch="remeasure")
        self.r.write(BASELINE, text.replace("fanout\tA\t12", "fanout\tA\t11"), at=main)
        self.r.commit("main: a fall", at=main)
        self.r.push(at=main)
        case_check_entry(self.r.path, eid, *on_clock(self.clock))
        e = self.entry(eid)
        # A ROW ONLY A REGEN DECIDES IS NO BOUNCE: held in its place, its agent told ONE command
        self.assertEqual(e["status"], "queued")
        self.assertEqual(e["regen_hold"]["cmd"], f"cd {wt} && ~/bin/agentctl land")
        self.assertIn(f"REGEN NEEDED {eid}: its {BASELINE} kept origin/main's rows where both sides changed them", e["why"])
        self.assertIn(f"it keeps its place in the queue: run `cd {wt} && ~/bin/agentctl land`", e["why"])
        self.assertIn("runs `scripts/regen` on this machine", e["why"])
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))  # held: not checked again, not rejected
        self.assertEqual(self.entry(eid)["status"], "queued")
        hold = A.process_store(A.epoch_now).item("change", eid)["data"]["hold"]  # 2026-11-20, phase8-units: it read "an infra failure"
        self.assertEqual(hold["kind"], "regen", hold)
        self.assertIn(f"its agent's regeneration of {BASELINE}: `cd {wt} && ~/bin/agentctl land`", hold["why"])
        self.assertNotIn("infra", hold["why"])
        started = []  # THE LAPTOP ANSWERS A REGEN HOLD ITSELF: the sync runs the one command, once per head
        saved = A.spawn_detached
        A.spawn_detached = lambda argv, **kw: started.append((argv[-1], kw.get("cwd")))
        try:
            self.assertEqual(len(A.answer_regen_holds(self.d, A.CurrentStore(A.process_store, A.epoch_now), self.answered)), 1)
            self.assertEqual(started, [("land", wt)])
            self.assertEqual(A.answer_regen_holds(self.d, A.CurrentStore(A.process_store, A.epoch_now), self.answered), [], "once per change and head")
        finally:
            A.spawn_detached = saved
        later = self.change("later", files={"web/src/main/L.scala": "l\n"})
        self.r.write("web/src/main/BROKEN.scala", "", at=wt)  # its agent ran the command: rebased, regenerated
        self.r.commit("rise: regenerated", at=wt)
        again = self.queued(wt)[0]
        self.assertEqual(self.entry(again)["seq"], self.entry(eid)["seq"], "the held change's place")
        self.assertLess(self.entry(again)["seq"], self.entry(later)["seq"])
        self.assertEqual(self.entry(again)["queued_since"], A.entry_queued_since(self.entry(eid)), "and its queue age")
        self.assertEqual(self.entry(eid)["status"], "superseded")

    def test_an_overdue_regen_hold_recovers_and_is_never_rejected(self):
        """The owner, 2026-11-20: "2 drop the reject". A REGEN NEEDED hold nobody answered within its bound is never
        NOT LANDED: the regeneration is run again (the laptop's sync starts `agentctl land` once more), and when the
        hold still stands after REGEN_RECOVERY_WAIT, the owner is told ONCE what is held and why."""
        self.assertNotIn("regen-expiry", A.POLICIES, "the 24-h reject is struck from the registry")
        wt = self.r.worktree("wt-rise", branch="rise")
        with open(os.path.join(wt, BASELINE)) as f:
            text = f.read()
        self.r.write(BASELINE, text.replace("fanout\tA\t12", "fanout\tA\t13"), at=wt)
        self.r.write("web/src/main/BROKEN.scala", "the ratchet measures a rise\n", at=wt)
        self.r.commit("rise: a dependency\n\nCoupling: needed", at=wt)
        eid = self.queued(wt)[0]
        main = self.r.worktree("wt-remeasure", branch="remeasure")
        self.r.write(BASELINE, text.replace("fanout\tA\t12", "fanout\tA\t11"), at=main)
        self.r.commit("main: a fall", at=main)
        self.r.push(at=main)
        case_check_entry(self.r.path, eid, *on_clock(self.clock))
        self.assertEqual(self.entry(eid)["status"], "queued")
        started = []
        saved = A.spawn_detached
        A.spawn_detached = lambda argv, **kw: started.append((argv[-1], kw.get("cwd")))
        self.addCleanup(setattr, A, "spawn_detached", saved)
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        A.answer_regen_holds(self.d, A.CurrentStore(A.process_store, A.epoch_now), self.answered)
        self.assertEqual(started, [("land", wt)], "the laptop answers it once")
        t0 = time.time() + A.CONFLICT_PLACE_KEPT + 60
        for t in (t0, t0 + 60):  # overdue: recovered, once, never rejected
            case_tick(self.r.path, self.d, *on_clock(FakeClock(t)))
            self.assertEqual(self.entry(eid)["status"], "queued", self.entry(eid).get("why"))
        evs = A.process_store(A.epoch_now).item_events("change", eid)
        self.assertEqual(len([ev for ev in evs if ev["kind"] == "regen.recover"]), 1, [ev["kind"] for ev in evs])
        self.assertFalse(any("NOT LANDED" in (ev.get("text") or "") for ev in evs))
        self.assertEqual(A.process_store(A.epoch_now).item("change", eid)["data"]["regen_round"], 1)
        A.answer_regen_holds(self.d, A.CurrentStore(A.process_store, A.epoch_now), self.answered)
        self.assertEqual(started, [("land", wt), ("land", wt)], "the regeneration is run again")
        self.assertEqual(A.process_store(A.epoch_now).item("change", eid)["data"]["regen_answered"], 1, "the laptop says it answered")
        later = t0 + A.REGEN_RECOVERY_WAIT + 60
        for t in (later, later + 60, later + A.CONFLICT_PLACE_KEPT):  # still held: the owner is told once
            case_tick(self.r.path, self.d, *on_clock(FakeClock(t)))
            self.assertEqual(self.entry(eid)["status"], "queued")
        told = [ev for ev in A.process_store(A.epoch_now).item_events("change", eid) if ev["kind"] == "regen.escalate"]
        self.assertEqual(len(told), 1, "escalated once")
        self.assertEqual(told[0]["severity"], "escalate")
        self.assertEqual(A.event_audience(A.process_store(A.epoch_now), told[0], A.process_store(A.epoch_now).item("change", eid), A.epoch_now()), "owner")
        self.assertIn(f"REGEN HELD {eid}", told[0]["text"])
        self.assertIn(BASELINE, told[0]["text"])
        self.assertIn(f"`cd {wt} && ~/bin/agentctl land`", told[0]["text"])
        self.assertIn("laptop or its JVM", told[0]["text"])

    def test_a_stale_change_main_moved_under_is_rebased_in_the_check_tree_and_goes_on(self):
        """The 3-way rebase of a non-generated change: main changed the same file in another hunk since the change
        queued -- it is picked onto the new main in its check tree and lands, never bounced to its agent."""
        wiring = "worker/src/fixtures/scala/tools/TestWiring.scala"
        lines = [f"wire {i}\n" for i in range(10)]
        wt = self.r.worktree("wt-mine", branch="mine")
        self.r.write(wiring, "".join(lines[:9] + ["wire 9 mine\n"]), at=wt)
        self.r.commit("mine: rewire the last", at=wt)
        eid = self.queued(wt)[0]
        other = self.r.worktree("wt-other", branch="other")
        self.r.write(wiring, "".join(["wire 0 theirs\n"] + lines[1:]), at=other)
        self.r.commit("other: rewire the first", at=other)
        self.r.push(at=other)
        case_check_entry(self.r.path, eid, *on_clock(self.clock))
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.entry(eid)["status"], "landed", self.entry(eid).get("why"))
        on_main = sh(self.r.root, "git", "--git-dir", self.r.bare, "show", f"main:{wiring}")
        self.assertIn("wire 0 theirs", on_main)
        self.assertIn("wire 9 mine", on_main)

    def test_a_place_kept_never_reuses_an_id_number(self):
        """Queue simulator, replay 2026-11-17 seed 1006: the entry that took a bounced entry's place carried its old
        seq, so the next submission drew the number just used -- one id for two submissions in the same second, and
        the second answered with the first entry (lost)."""
        d = os.path.join(self.tmp.name, "ids")
        os.makedirs(os.path.join(d, "entries"))
        now = A.iso_at(A.epoch_now())
        put_change(A.CurrentStore(A.process_store, A.epoch_now), d, {"id": "a-1", "seq": 1, "worktree": "/w", "branch": "b", "status": "rejected",
                         "conflict_files": ["x"], "decided": now, "created": now})
        put_change(A.CurrentStore(A.process_store, A.epoch_now), d, {"id": "o-2", "seq": 2, "worktree": "/o", "branch": "o", "status": "queued", "created": now})
        first, _ = A.queue_change(A.CurrentStore(A.process_store, A.epoch_now), d, {"worktree": "/w", "branch": "b", "head": "1" * 40})
        second, _ = A.queue_change(A.CurrentStore(A.process_store, A.epoch_now), d, {"worktree": "/x", "branch": "x", "head": "2" * 40})
        self.assertEqual((first["seq"], first["drawn"]), (1, 3), "its old place, a new number")
        self.assertEqual(second["drawn"], 4)
        self.assertNotEqual(first["id"].rsplit("-", 1)[1], second["id"].rsplit("-", 1)[1])

    def test_the_change_item_carries_its_queue_age(self):
        e = {"id": "x", "created": "2026-11-19T06:57:41Z", "worktree": "/w", "head": "h"}
        self.assertEqual(A.change_item_fields(e)["submitted_at"], A.parse_time("2026-11-19T06:57:41Z").timestamp())
        self.assertEqual(A.change_item_fields({**e, "queued_since": 5.0})["submitted_at"], 5.0)

    def test_a_real_conflict_bounces_naming_its_files_and_the_commit_of_main_that_caused_it(self):
        wiring = "worker/src/fixtures/scala/tools/TestWiring.scala"
        wt = self.r.worktree("wt-mine", branch="mine")
        self.r.write(wiring, "mine\n", at=wt)
        self.r.commit("mine: rewire", at=wt)
        eid = self.queued(wt)[0]
        other = self.r.worktree("wt-other", branch="other")
        self.r.write(wiring, "theirs\n", at=other)
        culprit = self.r.commit("other: rewire differently", at=other)
        self.r.push(at=other)
        case_check_entry(self.r.path, eid, *on_clock(self.clock))
        e = self.entry(eid)
        self.assertEqual(e["status"], "rejected")
        self.assertIn(f"it conflicts in {wiring} (changed on main by {culprit[:10]} other: rewire differently)", e["why"])
        self.assertEqual(e["conflict_files"], [wiring])

    def test_the_change_requeued_after_resolving_a_conflict_keeps_its_place(self):
        """Only a real conflict reaches the agent, and resolving it costs no queue place: the change queued again from
        the same worktree and branch takes the rejected entry's place (its seq), ahead of what queued meanwhile."""
        wiring = "worker/src/fixtures/scala/tools/TestWiring.scala"
        wt = self.r.worktree("wt-mine", branch="mine")
        self.r.write(wiring, "mine\n", at=wt)
        self.r.commit("mine: rewire", at=wt)
        first = self.queued(wt)[0]
        other = self.r.worktree("wt-other", branch="other")
        self.r.write(wiring, "theirs\n", at=other)
        self.r.commit("other: rewire differently", at=other)
        self.r.push(at=other)
        case_check_entry(self.r.path, first, *on_clock(self.clock))
        self.assertEqual(self.entry(first)["status"], "rejected")
        later = self.change("later", files={"web/src/main/L.scala": "l\n"})
        sh(wt, "git", "fetch", "-q", "origin")
        sh(wt, "git", "rebase", "-q", "-X", "theirs", "origin/main")  # the agent resolves it
        again = self.queued(wt)[0]
        self.assertEqual(self.entry(again)["seq"], self.entry(first)["seq"], "its old place")
        self.assertLess(self.entry(again)["seq"], self.entry(later)["seq"])
        self.assertEqual(self.entry(again)["requeued_from"], first)


class HandWrittenTableTest(GeneratedQueueTest):
    """BATCHED CHECKS (the owner, 2026-11-20: "generated baselines are not conflicts"): a hand-written table merged row
    by row -- movies' coupling-exemptions.tsv, coupling-layers.tsv, the judgements -- registered with no regen command.
    Two changes adding or editing disjoint rows are batched, never held; a row both change stays the author's
    conflict, and never takes one side's row provisionally (no ratchet would judge a lost exemption)."""

    def setUp(self):
        super().setUp()
        with open(os.environ["AGENTCTL_RED_REPOS"], "w") as f:
            json.dump({"repos": [{"repo": A.slug(self.r.path), "gate": [["Main", "main.yml"]],
                                  "generated": [{"paths": [BASELINE]}]}]}, f)
        for c in A.PROCESS_CACHES:
            c.clear()

    def test_disjoint_rows_are_no_hold_and_merge_in_the_batch(self):
        ea = self.change("a", {"ce\tservices": 6}, {"web/src/main/B.scala": "b\n"})
        eb = self.change("b", {"ce\ttools": 1}, {"worker/src/main/C.scala": "c\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.started, [], "both wait for the backlog batch: no overlap hold")
        self.drive_as("server")
        self.assertEqual([self.entry(x)["status"] for x in (ea, eb)], ["landed", "landed"])
        self.assertIn("ce\tservices\t6\nce\ttools\t1\n", self.baseline_on_main(), "both rows")
        self.assertEqual(self.regen_runs(), 0)

    def test_a_row_both_change_is_never_kept_provisionally(self):
        ea = self.change("a", {"fanout\tA": 13}, {"web/src/main/A.scala": "a\na2\n"})
        eb = self.change("b", {"fanout\tA": 14}, {"worker/src/main/C.scala": "c\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.drive_as("server")
        self.assertEqual(self.regen_runs(), 0)
        self.assertEqual(self.entry(eb)["batch_alone"], "regen", "b falls out of the stack, its why in the log")
        self.assertIn("a row both sides changed in test/resources/coupling-baseline.tsv, which no regen command decides",
                      open(os.path.join(self.d, "processor.log")).read())
        self.assertNotEqual(self.entry(eb)["status"], "landed", "never landed on a's row")


MIXED = "test/resources/scala-mixed-baseline.tsv"
MIXED_HEADER = "# THE SCALA MIXED BASELINE\n# kind<TAB>key<TAB>value\nlimit\tmixed\t0\nlimit\tclock-reads\t1\n"
MIXED_ROWS = [("mixed\tweb/A.scala:A.run", 4), ("mixed\tweb/B.scala:B.run", 5), ("mixed\tweb/C.scala:C.run", 3),
              ("clock-reads\tweb/A.scala:A.run", 2), ("clock-reads\tweb/B.scala:B.run", 2)]
# the movies tool's shape: `scripts/quality-report --update` measures the combined tree (here the rows of MEASURED) and
# records them, exiting 1 when a row would RISE over the baseline in the tree (quality_ratchet.py update)
MIXED_REGEN = """#!/usr/bin/env python3
import sys
open("@LOG@", "a").write("ran\\n")
rows = lambda text: {tuple(l.split("\\t")[:2]): int(l.split("\\t")[2]) for l in text.splitlines() if l and l[0] != "#"}
old, new = rows(open("@PATH@").read()), rows(open("MEASURED").read())
rose = sorted(k for k, v in new.items() if k in old and v > old[k])
if rose:
    print("quality: RISES RECORDED IN @PATH@", file=sys.stderr)
    sys.exit(1)
open("@PATH@", "w").write(open("MEASURED").read())
"""


class MixedBaselineQueueTest(GeneratedQueueHelpers, test_backlog_batch.BacklogBatchTest):
    """2026-12-02: measure-tasks, resolve-cas, nosync-tests, clock-chains2, snapshot-cont-reads and concurrent-pkg each
    `held: its check waits for X: both change test/resources/scala-mixed-baseline.tsv`, then `no longer applies ...
    conflicts in scala-mixed-baseline.tsv`. The baseline is registered as red-repos.json registers it (its real entry,
    the regen command swapped for a stand-in of `scripts/quality-report --update`)."""
    baseline = MIXED
    header, rows = MIXED_HEADER, MIXED_ROWS
    siblings_exist = True  # False: the entry's other files are not on main yet (a rule's baseline still on its branch)

    def setUp(self):
        with open(os.path.join(os.path.dirname(HERE), "red-repos.json")) as f:  # before the fakes: a failure restores none
            real = next(c for c in A.red_repos_parse(json.load(f)) if c["repo"] == "pawelkrupinski/movies")
        entry = next((g for g in real["generated"] if self.baseline in g["paths"]), None)
        if entry is None:
            self.fail(f"red-repos.json registers no entry regenerating {self.baseline}")
        super().setUp()
        self.regen_log = os.path.join(self.tmp.name, "regen-ran")
        text = self.header + "".join(f"{k}\t{v}\n" for k, v in self.rows)
        self.r.write("scripts/regen", MIXED_REGEN.replace("@LOG@", self.regen_log).replace("@PATH@", self.baseline))
        os.chmod(os.path.join(self.r.path, "scripts/regen"), 0o755)
        for sibling in entry["paths"] if self.siblings_exist else ():  # the entry's other files, written by the same command
            self.r.write(sibling, "# rows\n")
        self.r.write(self.baseline, text)
        self.r.write("MEASURED", text)
        self.r.write("worker/src/fixtures/scala/tools/TestWiring.scala", "wire\n")
        self.r.commit("the baseline, its regen stand-in")
        self.r.push()
        self.register_generated([{**entry, "regen": "scripts/regen"}])

    def row(self, name: str) -> str:
        """The baseline's row key of the stand-in method or source `name` (A, B, C)."""
        return next(k for k, _ in self.rows if k.endswith(f"{name}.run") or k.endswith(f"{name}.scala"))

    def measured(self, text):
        return {"MEASURED": text}

    def table_with(self, name: str, value: int) -> str:
        """The baseline's text with the row of `name` at value (what a tree measuring it so records)."""
        return self.header + "".join(f"{k}\t{value if k == self.row(name) else v}\n" for k, v in self.rows)

    def test_two_lanes_dropping_adjacent_rows_land_in_one_batch_with_no_help(self):
        ea = self.change("a", {self.row("A"): None}, {"web/src/main/A.scala": "a\n"})
        eb = self.change("b", {self.row("B"): None}, {"worker/src/main/C.scala": "c\n"})
        self.assertTrue(A.pair_conflict(self.r.path, self.entry(ea), self.entry(eb)), "git alone conflicts here")
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.started, [], "neither holds the other: both wait for the one backlog batch")
        self.drive_as("sync")
        self.assertEqual([self.entry(x)["status"] for x in (ea, eb)], ["landed", "landed"])
        on_main = self.baseline_on_main()
        self.assertNotIn(self.row("A") + "\t", on_main)
        self.assertNotIn(self.row("B") + "\t", on_main)
        self.assertIn(f"{self.row('C')}\t{dict(self.rows)[self.row('C')]}\n", on_main)
        self.assertEqual(self.regen_runs(), 0, "disjoint rows merge: no sbt job")

    def test_a_change_behind_one_in_flight_on_the_baseline_alone_is_not_an_overlap_conflict(self):
        eo = self.change("older", {self.row("A"): None}, {"identity/src/main/I.scala": "i\n"})
        ey = self.change("younger", {self.row("B"): None}, {"identity/src/main/J.scala": "j\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual([x for x in self.inbox() if "CONFLICTS" in json.dumps(x)], [], "no conflict to tell")
        self.assertEqual(self.started, [])

    def test_one_row_both_lower_is_regenerated_over_the_combined_tree(self):
        ea = self.change("a", {self.row("C"): 2}, {"MEASURED": self.table_with("C", 2), "web/src/main/A.scala": "a\n"})
        eb = self.change("b", {self.row("C"): 1}, {"worker/src/main/C.scala": "c\n"})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.drive_as("sync")
        self.assertEqual([self.entry(x)["status"] for x in (ea, eb)], ["landed", "landed"])
        self.assertEqual(self.regen_runs(), 1, "one regeneration for the batch")
        self.assertIn(f"{self.row('C')}\t2\n", self.baseline_on_main(), "the combined tree's measure")

    def test_a_rise_the_regeneration_would_record_is_never_admitted(self):
        ea = self.change("a", {self.row("C"): 2}, {"web/src/main/A.scala": "a\n"})
        eb = self.change("b", {self.row("C"): 1}, {"MEASURED": self.table_with("C", 9)})
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.drive_as("sync")
        self.assertEqual(self.entry(eb)["batch_alone"], "regen", "the stand-in exits 1 on a rise: b is left out")
        self.assertIn("RISES RECORDED", open(os.path.join(self.d, "processor.log")).read())
        self.assertNotIn("\t9\n", self.baseline_on_main(), "no rise reached main")
        self.assertNotEqual(self.entry(ea)["status"], "rejected")

    def test_a_source_both_change_still_holds_beside_the_baseline(self):
        wiring = "worker/src/fixtures/scala/tools/TestWiring.scala"
        eo = self.change("older", {self.row("A"): 3}, {wiring: "o\n"})
        ey = self.change("younger", {self.row("B"): 4}, {wiring: "y\n"})
        self.assertTrue(A.pair_conflict(self.r.path, self.entry(eo), self.entry(ey)), "a real conflict, the source's")
        case_tick(self.r.path, self.d, *on_clock(A.Clock()))
        self.assertEqual(self.started, [eo])
        hold = A.process_store(A.epoch_now).item("change", ey)["data"]["hold"]
        self.assertEqual((hold["kind"], hold["files"]), ("overlap", [wiring]), "the source alone, never the baseline")


HAND_JSON = "test/resources/scala-hand-json-baseline.tsv"


class HandJsonBaselineQueueTest(MixedBaselineQueueTest):
    """2026-12-14: every movies JSON lane records its falls in scala-hand-json-baseline.tsv (`scripts/quality-report
    --update`), and the queue held each behind the one before it (`CONFLICTS ... both change
    test/resources/scala-hand-json-baseline.tsv: its check waits for ...`), then `no longer applies` once that landed: a
    rebase, an --update, a precheck and a requeue, about five a day at 20-40 min each. Registered with the entry that
    regenerates it, it is no overlap: the changes assemble into one batch, rows merged or the command run once over
    the combined tree, a rise refused."""
    baseline = HAND_JSON
    header = "# THE SCALA HAND-JSON BASELINE\nlimit\thand-json\t0\n"
    rows = [("hand-json\tweb/src/main/A.scala", 4), ("hand-json\tweb/src/main/B.scala", 5),
            ("hand-json\tweb/src/main/C.scala", 3)]


class FamilyBaselineQueueTest(MixedBaselineQueueTest):
    """2026-12-14: the family rule's baseline (`scripts/quality-report --update`) was unregistered, so a batch whose members
    each moved a family score was rejected by movies' fall lock (CI #4051, `FAMILY FELL BELOW ... UNRECORDED:
    tools.HttpFetch 107 -> 103`): two changes moving only it assemble into one batch, the command run over the tree."""
    baseline = "test/resources/scala-family-baseline.tsv"
    header = "# THE SCALA FAMILY BASELINE\nlimit\tfamily\t10\n"
    rows = [("family\tweb/src/main/A.scala", 107), ("family\tweb/src/main/B.scala", 50), ("family\tweb/src/main/C.scala", 30)]


class UnbornSiblingsQueueTest(FamilyBaselineQueueTest):
    """An entry registers paths not on main yet (the family and ports baselines before their rules land): the regen's
    staging (`git add -A -- <every path>`) must not die on the absent ones, which would stage the baseline too."""
    siblings_exist = False


class PortsBaselineQueueTest(FamilyBaselineQueueTest):
    """The port-decorators rule's baseline, registered with the same entry."""
    baseline = "test/resources/scala-ports-baseline.tsv"
    header = "# THE SCALA PORTS BASELINE\nlimit\tport-bare-impl\t0\n"
    rows = [("port-bare-impl\tweb/src/main/A.scala", 4), ("port-bare-impl\tweb/src/main/B.scala", 5),
            ("port-bare-impl\tweb/src/main/C.scala", 3)]


for _cls in (GeneratedQueueTest, HandWrittenTableTest, MixedBaselineQueueTest):
    for _name in dir(test_backlog_batch.BacklogBatchTest):  # its setUp only, not its tests
        if _name.startswith("test_") and _name not in _cls.__dict__ and (
                _cls is MixedBaselineQueueTest or _name not in GeneratedQueueTest.__dict__):
            setattr(_cls, _name, None)
for _name in list(GeneratedQueueTest.__dict__):  # nor the generated tests (a regen command registered) twice
    if _name.startswith("test_") and _name not in HandWrittenTableTest.__dict__:
        setattr(HandWrittenTableTest, _name, None)

if __name__ == "__main__":
    unittest.main()
