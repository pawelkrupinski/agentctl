"""~/bin's own pre-push hook (hooks/pre-push): the suite it runs stays in the hook's process group.

2026-11-06: `agentctl land` of ~/bin ended twice with "stalled push ... no output and no CPU for 20 min" and its landing
lease lost, though the suite passed by hand in 162 s. GNU timeout puts the command in a process group of its own, so
land's progress watcher (land.py group_cpu_seconds, by the push's process group) saw neither output nor CPU."""
import os, pwd, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(os.path.dirname(HERE), "hooks", "pre-push")


# Run from a git hook (the pre-push this suite runs in), GIT_DIR and friends name the PUSHING repository: every git
# call here takes an environment without them, or it reads that repository instead of the scratch one.
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@t")


# The hook's GNU timeout: the harness's hermetic PATH may leave out where the laptop has it (~/.local/bin).
TIMEOUT = shutil.which("timeout") or next((p for p in ("/usr/bin/timeout", "/opt/homebrew/bin/timeout",
                                                         os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".local/bin/timeout"))
                                           if os.access(p, os.X_OK)), None)
if TIMEOUT:
    ENV["PATH"] = os.path.dirname(TIMEOUT) + os.pathsep + ENV.get("PATH", "")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=ENV).stdout.strip()


class BinPrePushHookTest(unittest.TestCase):
    @unittest.skipUnless(TIMEOUT, "no GNU timeout on this machine: the hook cannot run here")
    def test_the_suite_runs_in_the_pushs_process_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(os.path.join(repo, "tests"))
            mark = os.path.join(tmp, "pgid")
            with open(os.path.join(repo, "tests", "run.py"), "w") as f:
                f.write(f"import os\nopen({mark!r}, 'w').write(str(os.getpgrp()))\nprint('OK')\n")

            git(tmp, "init", "-q", repo)
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            sha = git(repo, "rev-parse", "HEAD")
            p = subprocess.Popen(["sh", HOOK, "origin", "x"], cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, env=ENV, start_new_session=True)
            out, errs = p.communicate(f"refs/heads/main {sha} refs/heads/main {'0' * 39}1\n", timeout=60)
            self.assertEqual(p.returncode, 0, errs)
            self.assertEqual(open(mark).read(), str(p.pid), "the suite ran in a process group of its own")


    @unittest.skipUnless(TIMEOUT, "no GNU timeout on this machine: the hook cannot run here")
    def test_the_tree_is_built_under_the_chosen_directory_owned_by_the_hook_and_removed_and_unregistered_after(self):
        """2026-12-06: the trees of landings piled up under $TMPDIR (`prunable` rows in `git worktree list`) and their file
        events swamped fseventsd. The hook builds under devtools/prepushdir.py's directory (here: $TMPDIR, the scratch repo has
        no devtools), writes its pid beside the tree, and leaves neither the directory nor the registration."""
        with tempfile.TemporaryDirectory() as tmp:
            repo, scratch = os.path.join(tmp, "repo"), os.path.join(tmp, "trees")
            os.makedirs(os.path.join(repo, "tests"))
            os.makedirs(scratch)
            mark = os.path.join(tmp, "seen")
            with open(os.path.join(repo, "tests", "run.py"), "w") as f:
                f.write(f"import os\nd = os.path.dirname(os.getcwd())\nopen({mark!r}, 'w').write(os.getcwd() + chr(10) + "
                        f"open(os.path.join(d, 'owner.pid')).read())\nprint('OK')\n")
            git(tmp, "init", "-q", repo)
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            sha = git(repo, "rev-parse", "HEAD")
            p = subprocess.run(["sh", HOOK, "origin", "x"], cwd=repo, input=f"refs/heads/main {sha} refs/heads/main {'0' * 39}1\n",
                               capture_output=True, text=True, env=dict(ENV, TMPDIR=scratch), timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            cwd, owner = open(mark).read().strip().split("\n")
            self.assertEqual(os.path.dirname(os.path.dirname(os.path.realpath(cwd))), os.path.realpath(scratch))
            self.assertTrue(owner.isdigit(), "the hook's pid, written beside the tree")
            self.assertEqual(os.listdir(scratch), [], "the directory is gone")
            self.assertEqual(git(repo, "worktree", "list").count("\n"), 0, "and so is the registration")

    @unittest.skipUnless(TIMEOUT, "no GNU timeout on this machine: the hook cannot run here")
    def test_the_suites_bound_grows_with_the_laptops_load(self):
        """2026-11-21: two pushes of d2be9d3 were refused as SUITE TIMEOUT after 280 s with no test failing (1005, then
        1522 of 1755 run) while other agents' what-ifs held the laptop at load 30 on 18 cores. The bound scales with
        load per core, the suite's own workers counted (1x to 4x), and the per-test timeout with it (2026-11-22:
        queue_sim's mutation 1 timed out at load 290 and refused a push with nothing wrong)."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(os.path.join(repo, "tests"))
            mark = os.path.join(tmp, "argv")
            with open(os.path.join(repo, "tests", "run.py"), "w") as f:
                f.write(f"import sys\nopen({mark!r}, 'w').write(' '.join(sys.argv[1:]))\nprint('OK')\n")
            git(tmp, "init", "-q", repo)
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            sha = git(repo, "rev-parse", "HEAD")
            home = os.path.join(tmp, "home")  # no suite-wall.json: the base is the 280 s floor, not this machine's last run
            os.makedirs(home)
            for load, want, per_test in (("9.0", "280", "60"), ("36.0", "684", "146"), ("200", "1120", "240")):
                env = dict(ENV, HOME=home, AGENTCTL_PREPUSH_LOAD=load, AGENTCTL_PREPUSH_CORES="18")
                p = subprocess.run(["sh", HOOK, "origin", "x"], cwd=repo, input=f"refs/heads/main {sha} refs/heads/main "
                                   f"{'0' * 39}1\n", capture_output=True, text=True, env=env, timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(open(mark).read(), f"-j 8 --suite-timeout {want} --timeout {per_test}", load)


    @unittest.skipUnless(TIMEOUT, "no GNU timeout on this machine: the hook cannot run here")
    def test_the_suites_load_factor_counts_its_own_workers(self):
        """2026-11-27: 48f4bd1 (a vendor sync) was refused as SUITE TIMEOUT at 560 s (1413 tests run, none failing):
        the load sampled before the suite, 17.6 on 18 cores, gave the factor 1, and the suite's own 8 workers then put
        ~26 runnable threads on 18 cores. The factor is (load + the suite's 8 workers) / cores."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(os.path.join(repo, "tests"))
            mark = os.path.join(tmp, "argv")
            with open(os.path.join(repo, "tests", "run.py"), "w") as f:
                f.write(f"import sys\nopen({mark!r}, 'w').write(' '.join(sys.argv[1:]))\nprint('OK')\n")
            git(tmp, "init", "-q", repo)
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            sha = git(repo, "rev-parse", "HEAD")
            home = os.path.join(tmp, "home")
            os.makedirs(os.path.join(home, ".cache", "agentctl-tests"))
            with open(os.path.join(home, ".cache", "agentctl-tests", "suite-wall.json"), "w") as f:
                f.write('{"wall": 373.9}')
            env = dict(ENV, HOME=home, AGENTCTL_PREPUSH_LOAD="17.6", AGENTCTL_PREPUSH_CORES="18")
            p = subprocess.run(["sh", HOOK, "origin", "x"], cwd=repo, input=f"refs/heads/main {sha} refs/heads/main "
                               f"{'0' * 39}1\n", capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(open(mark).read(), "-j 8 --suite-timeout 797 --timeout 170")

    @unittest.skipUnless(TIMEOUT, "no GNU timeout on this machine: the hook cannot run here")
    def test_the_suites_bound_is_never_below_one_and_a_half_of_its_last_full_run(self):
        """2026-11-22: two pushes of 82b6231 ended SUITE TIMEOUT at 280 s (469, then 708 of 1839 tests run, none
        failing) at load 18-24 on 18 cores, where the whole suite took 415-525 s in every full run that day: the load
        factor alone cannot see a suite grown slower than its fixed base. The base is now 1.5 x the last full run's
        wall time (tests/run.py writes it to ~/.cache/agentctl-tests/suite-wall.json), never below 280 s."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(os.path.join(repo, "tests"))
            mark = os.path.join(tmp, "argv")
            with open(os.path.join(repo, "tests", "run.py"), "w") as f:
                f.write(f"import sys\nopen({mark!r}, 'w').write(' '.join(sys.argv[1:]))\nprint('OK')\n")
            git(tmp, "init", "-q", repo)
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "base")
            sha = git(repo, "rev-parse", "HEAD")
            home = os.path.join(tmp, "home")
            os.makedirs(os.path.join(home, ".cache", "agentctl-tests"))
            with open(os.path.join(home, ".cache", "agentctl-tests", "suite-wall.json"), "w") as f:
                f.write('{"wall": 400.0}')
            for load, want, per_test in (("9.0", "600", "128"), ("36.0", "1466", "314")):
                env = dict(ENV, HOME=home, AGENTCTL_PREPUSH_LOAD=load, AGENTCTL_PREPUSH_CORES="18")
                p = subprocess.run(["sh", HOOK, "origin", "x"], cwd=repo, input=f"refs/heads/main {sha} refs/heads/main "
                                   f"{'0' * 39}1\n", capture_output=True, text=True, env=env, timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(open(mark).read(), f"-j 8 --suite-timeout {want} --timeout {per_test}", load)

    @unittest.skipUnless(TIMEOUT, "no GNU timeout on this machine: the hook cannot run here")
    def test_a_vendored_only_push_runs_the_scoped_suite_and_skips_the_e2e_layer(self):
        """2026-11-27: VENDOR_DRIFT stayed open ~3 h: two fixers' correct 5-file sync hit its wall time, the full pre-push
        suite timing out at load 25-45. devtools/vendorscope.py reads the push's diff: `scoped sim=0 <tests>` runs only
        those tests (no stress lane, e2e or simulator gate), `full` everything."""
        for verdict, want_args, e2e_runs in (("scoped sim=0 test_vendored test_x", "test_vendored test_x", False), ("full", "", True)):
            with tempfile.TemporaryDirectory() as tmp:
                repo, marks = os.path.join(tmp, "repo"), os.path.join(tmp, "marks")
                os.makedirs(os.path.join(repo, "tests", "e2e"))
                os.makedirs(os.path.join(repo, "devtools"))
                os.makedirs(marks)
                with open(os.path.join(repo, "tests", "run.py"), "w") as f:
                    f.write(f"import sys\nopen({marks!r} + '/argv', 'w').write(' '.join(sys.argv[1:]))\n")
                with open(os.path.join(repo, "tests", "e2e", "run.py"), "w") as f:
                    f.write(f"open({marks!r} + '/e2e', 'w').write('ran')\n")
                with open(os.path.join(repo, "devtools", "vendorscope.py"), "w") as f:
                    f.write(f"print({verdict!r})\n")
                git(tmp, "init", "-q", repo)
                git(repo, "add", "-A")
                git(repo, "commit", "-qm", "base")
                base = git(repo, "rev-parse", "HEAD")
                with open(os.path.join(repo, "change.txt"), "w") as f:
                    f.write("x\n")
                git(repo, "add", "-A")
                git(repo, "commit", "-qm", "change")
                head = git(repo, "rev-parse", "HEAD")
                p = subprocess.run(["sh", HOOK, "origin", "x"], cwd=repo, input=f"refs/heads/main {head} refs/heads/main {base}\n",
                                   capture_output=True, text=True, env=dict(ENV, HOME=tmp), timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr)
                args = open(os.path.join(marks, "argv")).read()
                self.assertTrue(args.endswith(want_args), (verdict, args))
                self.assertEqual(os.path.exists(os.path.join(marks, "e2e")), e2e_runs, verdict)

    @unittest.skipUnless(TIMEOUT, "no GNU timeout on this machine: the hook cannot run here")
    def test_the_ratchets_refuse_and_a_missing_tool_blocks(self):
        """The ratchets (quality/ratchet.py) run after the suite: a refusal refuses the push, and so does a tool that
        cannot be installed -- never a skip."""
        cases = (("import sys\nprint(sys.executable)\n", "import sys\nsys.exit(0)\n", 0, "ratchets"),
                 ("import sys\nsys.exit('no network')\n", "import sys\nsys.exit(0)\n", 1, "not installed"),
                 ("import sys\nprint(sys.executable)\n",
                  "import sys\nprint('NEW cognitive f = 11')\nsys.exit(1 if sys.argv[1] == 'check' else 0)\n", 1,
                  "NEW cognitive f = 11"))
        for tools, ratchet_py, want_rc, want_text in cases:
            with tempfile.TemporaryDirectory() as tmp:
                repo = os.path.join(tmp, "repo")
                os.makedirs(os.path.join(repo, "tests"))
                os.makedirs(os.path.join(repo, "quality"))
                files = {"tests/run.py": "print('OK')\n", "quality/tools.py": tools,
                         "quality/ratchet.py": "print('ratchets: OK')\n" + ratchet_py}
                for name, text in files.items():
                    with open(os.path.join(repo, name), "w") as f:
                        f.write(text)
                git(tmp, "init", "-q", repo)
                git(repo, "add", "-A")
                git(repo, "commit", "-qm", "base")
                sha = git(repo, "rev-parse", "HEAD")
                p = subprocess.run(["sh", HOOK, "origin", "x"], cwd=repo, input=f"refs/heads/main {sha} refs/heads/main "
                                   f"{'0' * 39}1\n", capture_output=True, text=True, env=ENV, timeout=60)
                self.assertEqual(p.returncode, want_rc, p.stderr)
                self.assertIn(want_text, p.stderr)


class MutantBoundTest(unittest.TestCase):
    def test_a_mutant_scenario_s_bound_follows_the_per_test_timeout(self):
        sys.path.insert(0, HERE)
        import test_queue_sim
        saved = os.environ.get("AGENTCTL_TEST_TIMEOUT")
        try:
            for per_test, want in (("60", 50), ("240", 230)):
                os.environ["AGENTCTL_TEST_TIMEOUT"] = per_test
                self.assertEqual(test_queue_sim.MUTANT_BOUND(), want)
        finally:
            os.environ["AGENTCTL_TEST_TIMEOUT"] = saved if saved is not None else "60"


if __name__ == "__main__":
    unittest.main()


class BinPreCommitMainCheckoutTest(unittest.TestCase):
    """2026-11-25: agents committed straight into the live ~/bin twice (8c8f7c8, 4167951). The pre-commit hook refuses
    any commit made in a repository's main checkout; a linked worktree (~/bin-wt/*) commits freely."""
    HOOK = os.path.join(os.path.dirname(HERE), "hooks", "pre-commit")

    def commit_in(self, cwd):
        # the hook's own tool answers `red am-fixer`: this one always says "not a fixer" (exit 1)
        env = dict(ENV, AGENTCTL_HOOK_TOOL=os.path.join(HERE, "fixtures", "not-a-fixer"))
        return subprocess.run(["sh", self.HOOK], cwd=cwd, capture_output=True, text=True, env=env)

    def test_main_checkout_refused_and_worktree_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "bin")
            git(tmp, "init", "-q", repo)
            git(repo, "commit", "-q", "--allow-empty", "-m", "base")
            wt = os.path.join(tmp, "bin-wt-x")
            git(repo, "worktree", "add", "-q", "-b", "x", wt)
            main = self.commit_in(repo)
            self.assertEqual(main.returncode, 1, main.stderr)
            self.assertIn("git -C ~/bin worktree add -b <branch> ~/bin-wt/<name> origin/main", main.stderr)
            linked = self.commit_in(wt)
            self.assertEqual(linked.returncode, 0, linked.stderr)
