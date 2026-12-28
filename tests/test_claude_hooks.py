"""THE SHARED CLAUDE CODE GUARDS (claude-hooks/, lib/agentctl/claudehooks.py): each guard run as Claude Code runs it -- its
entry, the event as JSON on stdin, the repository's table as --table -- and judged by its exit code (2 = denied) and
stderr. One copy for every repository (the owner, 2026-12-28: "share these"), so it is held to BOTH repositories' specs:

  - movies': the black-box specs it carried (tests/claude_hooks/*-guard-test.sh, ported from movies' scripts/claude-hooks
    with the guards), run against movies' table (tests/claude_hooks/movies-guards.tsv);
  - bitcashier core's: the cases of its bin/test_claude_hooks.py (ported from movies at d23cf82e83, with core's runners),
    below, against core's table (tests/claude_hooks/core-guards.tsv);
  - the table itself (guardtable.parse) and the poll guard's scratch-script reads through an in-memory disk."""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from typing import Any, Dict, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_agentctl import A  # noqa: E402,F401 (the harness: HOME, PATH, git config; puts lib on the path)
from agentctl import guardtable, unboundedpoll  # noqa: E402
from agentctl.guardtable import RootCommand  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ENTRIES = os.path.join(os.path.dirname(HERE), "claude-hooks")
SPECS = os.path.join(HERE, "claude_hooks")
CORE_TABLE = os.path.join(SPECS, "core-guards.tsv")


def run(hook: str, command: str, background: bool = False, stdin: Optional[str] = None,
        table: str = CORE_TABLE) -> Tuple[int, str]:
    """(exit code, stderr) of the guard for a Bash call running `command`; `stdin` replaces the event's JSON."""
    tool_input: Dict[str, Any] = {"command": command}
    if background:
        tool_input["run_in_background"] = True
    event = stdin if stdin is not None else json.dumps({"tool_name": "Bash", "cwd": "/", "tool_input": tool_input})
    done = subprocess.run([sys.executable, os.path.join(ENTRIES, hook), "--table", table], input=event,
                          capture_output=True, text=True, timeout=30)
    return done.returncode, done.stderr


class HookCase(unittest.TestCase):
    hook = ""

    def denied(self, what: str, command: str, background: bool = False) -> None:
        code, stderr = run(self.hook, command, background)
        self.assertEqual(2, code, f"{what}: expected denied, got {code}: {stderr}")
        self.assertIn(self.hook, stderr, what)

    def allowed(self, what: str, command: str, background: bool = False) -> None:
        code, stderr = run(self.hook, command, background)
        self.assertEqual(0, code, f"{what}: expected allowed, got {code}: {stderr}")


class MoviesSpecs(unittest.TestCase):
    """movies' black-box specs, each a bash script ending `all passed` (exit 0) or naming each case it failed."""

    def test_each_guard_passes_its_movies_spec(self):
        for guard in ("masked-exit", "foreground-wait", "unbounded-poll", "root-checkout"):
            with self.subTest(guard):
                done = subprocess.run(["bash", os.path.join(SPECS, guard + "-guard-test.sh")], capture_output=True,
                                      text=True, timeout=120)
                self.assertEqual(0, done.returncode, done.stdout + done.stderr)


class BrokenEvents(HookCase):
    """Base of each hook's cases: a hook that cannot read its event allows the command and says it broke."""

    def test_a_broken_event_never_blocks_and_says_so(self):
        if not self.hook:
            self.skipTest("the base of the hook cases names no hook")
        code, stderr = run(self.hook, "", stdin="not json")
        self.assertEqual(0, code)
        self.assertIn("the guard itself broke", stderr)
        for event in ("[1, 2]", '{"tool_input": {"command": 5}}', ""):
            self.assertEqual(0, run(self.hook, "", stdin=event)[0], event)


class MaskedExitGuard(BrokenEvents):
    hook = "masked-exit-guard"

    def test_denied(self):
        for what, command in [
            ("gov-sbt piped into grep and head", 'timeout 1500 python3 bin/gov-sbt "api/testOnly deploy.*" 2>&1 | grep -E "FAIL|Tests:" | head -30'),
            ("gov-sbt by path, no interpreter", 'bin/gov-sbt "unit" 2>&1 | tail -40'),
            ("a plain sbt batch piped into tail", 'sbt --batch "api/Test/test" | tail'),
            ("bin/ci/sbt through |&", 'FOO=1 /Users/p/bitcashier/core/bin/ci/sbt "api/Test/test" |& tail -5'),
            ("in a subshell", '(cd /x && python3 bin/gov-sbt compile) | tail -3'),
            ("in a brace group", '{ python3 bin/gov-sbt compile; } 2>&1 | tail -3'),
            ("unit-changed into grep", 'bin/unit-changed origin/main..HEAD | grep -v ok'),
            ("repository-guards into tail", 'bin/ci/repository-guards 2>&1 | tail -20'),
            ("ratchets into tee", 'RATCHET_BASE=x bin/ci/ratchets | tee "$log"'),
            ("mutation-check into head", 'bin/mutation-check origin/main..HEAD | head -50'),
            ("ci-wait into tail (its exit is the verdict)", 'bin/ci-wait --run 1 | tail -3'),
            ("a later line of a multi-line command", 'cd /x\npython3 bin/gov-sbt compile 2>&1 | tail -2'),
            ("after a heredoc", "cat > \"$out\" <<'EOF'\nhello | world\nEOF\npython3 bin/gov-sbt compile | tail"),
            ("inside bash -c", "bash -c 'python3 bin/gov-sbt unit 2>&1 | tail -20'"),
            ("inside sh -ec", 'sh -ec "cd /x; bin/unit-changed | tail"'),
            ("after timeout -s KILL", 'timeout -s KILL 900 python3 bin/gov-sbt x | tail'),
            ("after time -p, nice -n, env -u", 'time -p nice -n 5 env -u JAVA_OPTS python3 bin/gov-sbt x | tail'),
            ("python3 options before the script", 'python3 -I -B bin/gov-sbt x | tail'),
            ("continued with backslash-newline", 'python3 bin/gov-sbt unit \\\n  2>&1 \\\n  | tail -5'),
            ("the word pipefail in quoted text", "echo 'set +o pipefail'; python3 bin/gov-sbt x | tail"),
            ("the word pipefail in a commit message", "git commit -m 'run pipefail'; python3 bin/gov-sbt x | tail"),
            ("set +o pipefail turns it off", 'set -o pipefail; set +o pipefail; python3 bin/gov-sbt x | tail'),
            ("pipefail set only after the pipe", 'python3 bin/gov-sbt x | tail; set -o pipefail'),
            ("the word pipestatus in a comment", 'python3 bin/gov-sbt x | tail # pipestatus'),
        ]:
            with self.subTest(what):
                self.denied(what, command)

    def test_the_denial_says_why_and_what_to_do_instead(self):
        _, stderr = run(self.hook, 'python3 bin/gov-sbt compile | tail')
        self.assertIn("LAST command", stderr)
        self.assertIn("python3 bin/gov-sbt", stderr)

    def test_allowed(self):
        for what, command in [
            ("a run into a log, the status echoed, the log read", 'python3 bin/gov-sbt unit > "$log" 2>&1; echo "exit=$?"; grep -E "FAILED|Tests:" "$log" | tail -20'),
            ("under set -o pipefail", 'set -o pipefail; python3 bin/gov-sbt compile 2>&1 | tail -3'),
            ("under set -euo pipefail", 'set -euo pipefail; bin/unit-changed | tail -3'),
            ("set -e -o pipefail on an earlier line", 'set -e -o pipefail\npython3 bin/gov-sbt compile | tail -3'),
            ("continued, under pipefail", 'set -o pipefail; python3 bin/gov-sbt x \\\n  | tail'),
            ("--help through a filter", 'bin/unit-changed --help | head -3'),
            ("status read from PIPESTATUS", 'python3 bin/gov-sbt compile | tail -3; echo "${PIPESTATUS[0]}"'),
            ("status read from zsh's pipestatus", 'python3 bin/gov-sbt compile | tail -3; echo "exit=${pipestatus[1]}"'),
            ("bash -c writing the run to a log", "bash -c 'python3 bin/gov-sbt x > \"$log\" 2>&1'; tail \"$log\""),
            ("a group ending in another command", '(python3 bin/gov-sbt compile; echo done) | tail -1'),
            ("a runner checked with || before an unrelated pipe", 'python3 bin/gov-sbt compile || exit 1; ls -l | head'),
            ("the runner is the LAST stage", 'echo compile | python3 bin/gov-sbt compile'),
            ("a file that merely mentions it", 'grep -n gov-sbt CLAUDE.md | head'),
            ("sbt named, not run", 'which sbt | head -1'),
            ("sbt looked up by command -v", 'command -v sbt | head -1'),
            ("runner text inside a heredoc body", "cat > \"$out\" <<'EOF'\npython3 bin/gov-sbt compile | tail\nEOF"),
            ("a command shlex cannot read", 'echo "unterminated | python3 bin/gov-sbt x | tail'),
            ("git push through a filter (not a runner)", 'git push origin HEAD:main 2>&1 | tail -3'),
            ("gh run watch through a filter (not a runner)", 'gh run watch 123 --exit-status 2>&1 | tail -5'),
            ("a python script that is no runner", 'python3 bin/check-no-synchronized.py | tail'),
            ("python3 -c through a filter", 'python3 -c "print(1)" | head -1'),
            ("git log through head", 'git log --oneline origin/main..HEAD | head'),
        ]:
            with self.subTest(what):
                self.allowed(what, command)


class UnboundedPollGuard(BrokenEvents):
    hook = "unbounded-poll-guard"
    TASKS = "/private/tmp/claude-501/p/sess/tasks"

    def test_the_orphaned_watchers_are_denied_then_allowed_once_bounded(self):
        t = self.TASKS
        orphans = [
            'until grep -q DONE log; do sleep 10; done',
            f"S=/private/tmp/claude-501/p/sess; until [ -s $S/tasks/bkrpf1xal.output ]; do sleep 10; done; cut -c1-400 $S/tasks/bkrpf1xal.output",
            f"until grep -q bash32= {t}/barqbllbr.output 2>/dev/null; do sleep 10; done; cat {t}/barqbllbr.output",
            "cd ~ && until ssh -o ConnectTimeout=10 ci-runner 'journalctl -u x -n 30' 2>/dev/null | grep -q \"ff7eb6a\"; do sleep 30; done; echo seen",
            f"until ! pgrep -f waitland.sh >/dev/null; do sleep 15; done; tail -2 {t}/b37jb5q3h.output",
        ]
        import shlex
        for index, line in enumerate(orphans):
            with self.subTest(index):
                self.denied("unbounded", line, background=True)
                self.allowed("under timeout bash -c", f"timeout 7200 bash -c {shlex.quote(line)}", background=True)
                self.allowed("with a $SECONDS deadline", line.replace("; do sleep", " || [ $SECONDS -gt 7200 ]; do sleep", 1),
                             background=True)

    def test_the_fix_is_one_command(self):
        for loop, fix in [
            ('until grep -q DONE log; do sleep 10; done', '`bin/wait-for log --contains DONE --timeout 2h --poll 10`'),
            ("until grep -qE '^exit=' /x/l.log; do sleep 5; done", "`bin/wait-for /x/l.log '^exit=' --timeout 2h`"),
            (f"until [ -s {self.TASKS}/b.output ]; do sleep 30; done", f"`bin/wait-for {self.TASKS}/b.output --timeout 2h --poll 30`"),
        ]:
            with self.subTest(loop):
                self.assertIn(fix, run(self.hook, loop, True)[1])
        self.assertNotIn("Here:", run(self.hook, 'until [ -f a ] && grep -q X a; do sleep 5; done', True)[1])

    def test_denied(self):
        for what, command, background in [
            ("a loop that merely prints $SECONDS", 'while true; do sleep 5; echo $SECONDS; done', True),
            ("a while true poll", 'while true; do curl -s localhost:9000/health && break; sleep 2; done', True),
            ("a loop backgrounded with &", '(until grep -q x f; do sleep 5; done; echo y) & echo started', False),
            ("nohup bash -c ... &", "nohup bash -c 'while :; do date; sleep 60; done' > /dev/null 2>&1 &", False),
            ("a comparison nothing counts", 'until [ $(gh run list | grep -c completed) -ge 3 ]; do sleep 60; done', True),
            ("for ((;;)) with a sleep", 'for ((;;)); do date; sleep 5; done', True),
            ("tail -f", 'tail -f /x/log | grep --line-buffered ERROR', True),
            ("tail -F -n 0", 'tail -n 0 -F /x/log', True),
            ("a heredoc piped to bash", "bash <<'EOF'\nuntil [ -s /x/f ]; do sleep 5; done\nEOF", True),
            ("a scratchpad script written then run",
             "cat > /private/tmp/claude-501/p/s/scratchpad/w.sh <<'EOF'\nuntil grep -q x f; do sleep 5; done\nEOF\nbash /private/tmp/claude-501/p/s/scratchpad/w.sh", True),
            ("a gh run view poll loop", 'while true; do gh run view 1 --json status; sleep 30; done', True),
        ]:
            with self.subTest(what):
                self.denied(what, command, background)

    def test_scratchpad_scripts_on_disk(self):
        with tempfile.TemporaryDirectory() as work:
            scratch = os.path.join(work, "scratchpad")
            os.makedirs(scratch)
            watch, counted = os.path.join(scratch, "watch.sh"), os.path.join(scratch, "waitland.sh")
            with open(watch, "w") as f:
                f.write('#!/bin/bash\nwhile ! grep -q LANDED "$1"; do\n  sleep 30\ndone\n')
            with open(counted, "w") as f:
                f.write('#!/bin/bash\nset -uo pipefail\nfor i in $(seq 1 120); do\n  grep -q LANDED "$1" && exit 0\n  sleep 30\ndone\nexit 2\n')
            self.denied("an unbounded script run by bash", f"bash {watch} land.log", True)
            self.denied("run by path through a variable", f"W={scratch}; $W/watch.sh land.log", True)
            self.allowed("a counted script", f"bash {counted} land.log", True)
            self.allowed("the uncounted one under timeout", f"timeout 3600 bash {watch} land.log", True)

    def test_allowed(self):
        for what, command, background in [
            ("bin/wait-for (bounded by itself)", 'bin/wait-for /x/log --contains DONE --timeout 2h', True),
            ("bin/ci-wait", 'bin/ci-wait --workflow main-pipeline.yml --sha abc', True),
            ("gh run watch (ends with its run)", 'gh run watch 123 --exit-status', True),
            ("gh run watch in a && chain", 'git push origin HEAD:main && gh run watch 123', True),
            ("git push in the background", 'git push origin HEAD:main', True),
            ("gov-sbt (a repository script is never read)", 'python3 bin/gov-sbt "unit" > "$log" 2>&1', True),
            ("a counter with -lt", 'n=0; while [ $n -lt 60 ]; do grep -q x f && break; n=$((n+1)); sleep 5; done', True),
            ("an arithmetic counter", 'i=0; until grep -q x f || (( i > 100 )); do i=$((i+1)); sleep 5; done', True),
            ("a date +%s deadline", 'end=$(( $(date +%s) + 600 )); until grep -q x f || [ $(date +%s) -gt $end ]; do sleep 5; done', True),
            ("a loop that never sleeps", 'while read -r line; do echo "$line"; done < f', True),
            ("for over a range with a sleep", 'for i in {1..30}; do curl -s x && break; sleep 10; done', True),
            ("a quoted until/done in a grep", "grep -q 'until done' f; sleep 5", True),
            ("tail -f bounded by --pid", 'tail -f --pid=1234 /x/log', True),
            ("tail -f under timeout", 'timeout 600 tail -f /x/log', True),
            ("tail -n without follow", 'tail -n 50 /x/log', True),
            ("an unbounded loop in the FOREGROUND", 'until grep -q x f; do sleep 5; done', False),
            ("a && chain in the foreground is no &", 'until grep -q x f; do sleep 5; done && echo ok 2>&1', False),
            ("an unclosed quote", "until grep -q 'x f; do sleep 5; done", True),
        ]:
            with self.subTest(what):
                self.allowed(what, command, background)


class ForegroundWaitGuard(BrokenEvents):
    hook = "foreground-wait-guard"

    def test_denied(self):
        for what, command in [
            ("wait-for with a 170 s slice", 'bin/wait-for "$log" "exit=" --timeout 170'),
            ("wait-for with no timeout", 'cd /x && bin/wait-for /tmp/l "done"'),
            ("wait-for by absolute path after an env prefix", 'FOO=1 /Users/p/bitcashier/core/bin/wait-for f x --poll 5'),
            ("ci-wait, its bare --timeout in minutes", 'bin/ci-wait --run 123 --timeout 5'),
            ("ci-wait with no timeout", 'bin/ci-wait --workflow main-pipeline.yml --sha abc'),
            ("agentctl wait run", '~/bin/agentctl wait run 4242 --until landable'),
            ("agentctl wait file with a long timeout", 'agentctl wait file /x --timeout 600'),
            ("a wait after a timeout prefix", 'timeout 900 bin/wait-for f x; echo done'),
            ("a wait after a heredoc", "cat > f <<'EOF'\nbin/wait-for is text here\nEOF\nbin/wait-for f x"),
            ("timeout -k's duration is not the bound", 'timeout -k 5 900 bin/wait-for f x'),
            ("a prefix's bound holds only its own command", 'timeout 30 true; bin/wait-for f x'),
            ("a duration of 0 bounds nothing", 'timeout 0 bin/wait-for f x'),
            ("a long --signal form", 'timeout --signal TERM 900 bin/wait-for f x'),
            ("a day's duration is a day", 'timeout 1d bin/ci-wait --run 1'),
            ("ci-wait with --timeout=5 (minutes)", 'bin/ci-wait --run 1 --timeout=5'),
            ("an unbounded wait-for continued over lines", 'bin/wait-for f x \\\n  --poll 5'),
            ("inside bash -c", "bash -c 'bin/wait-for f x --timeout 600'"),
            ("inside sh -lc and zsh -c", 'sh -lc "bin/ci-wait --run 1 --timeout 5" ; zsh -c \'echo a;\nbin/wait-for f x\''),
        ]:
            with self.subTest(what):
                self.denied(what, command)

    def test_allowed(self):
        for what, command, background in [
            ("the same wait in the background", 'bin/wait-for "$log" "exit=" --timeout 7200', True),
            ("agentctl wait in the background", '~/bin/agentctl wait run 4242', True),
            ("wait-for bounded to a minute", 'bin/wait-for f x --timeout 60', False),
            ("ci-wait bounded to 30 s", 'bin/ci-wait --run 1 --timeout 30s', False),
            ("a timeout prefix of a minute", 'timeout 45 bin/wait-for f x', False),
            ("timeout's own options before its duration", 'gtimeout -k 5 30s bin/ci-wait --run 1', False),
            ("a named signal before the duration", 'timeout -s KILL 30 bin/wait-for f x', False),
            ("ci-wait --timeout=30s", 'bin/ci-wait --run 1 --timeout=30s', False),
            ("continued and bounded", 'bin/wait-for f x \\\n  --timeout 30', False),
            ("a bounded wait inside bash -c", "bash -c 'bin/wait-for f x --timeout 30'", False),
            ("bash -c under the prefix's bound", "timeout 45 bash -c 'bin/wait-for f x'", False),
            ("an unbounded wait in bash -c, in the background", "bash -c 'bin/wait-for f x'", True),
            ("bash -c that only names the tool", "bash -c 'grep wait-for CLAUDE.md'", False),
            ("--help", 'bin/wait-for --help', False),
            ("a command that only names the tool", 'grep -n wait-for CLAUDE.md; cat bin/ci-wait', False),
            ("agentctl's other subcommands", '~/bin/agentctl gov status', False),
            ("gh run watch (a short check is the caller's call)", 'gh run watch 123 --exit-status', False),
            ("git push", 'git push origin HEAD:main', False),
            ("gov-sbt in the foreground", 'python3 bin/gov-sbt "compile" > "$log" 2>&1', False),
        ]:
            with self.subTest(what):
                self.allowed(what, command, background)


class Table(unittest.TestCase):
    def test_every_setting_is_read(self):
        table, errors = guardtable.parse("# a comment\n\ntest-runner\tsbt sbtn\ntest-runner\tfail-before\n"
                                         "wait-for\tbin/wait-for\nci-wait\tbin/ci-wait\nlog-example\tx > \"$log\"\n"
                                         "worktree\tgit worktree add w\nroot-command\tsbt\tweb/run\tno\n"
                                         "root-command\tdev.sh\t-\tnever\n")
        self.assertEqual([], errors)
        self.assertEqual(frozenset({"sbt", "sbtn", "fail-before"}), table.test_runners)
        self.assertEqual(("bin/wait-for", "bin/ci-wait", 'x > "$log"', "git worktree add w"),
                         (table.wait_for, table.ci_wait, table.log_example, table.worktree))
        self.assertEqual((RootCommand("sbt", "web/run", "no"), RootCommand("dev.sh", None, "never")), table.root_commands)

    def test_a_bad_row_is_named_and_the_rest_still_hold(self):
        table, errors = guardtable.parse("test-runner\tsbt\nbogus\tx\nwait-for\nroot-command\tsbt\tweb/run\n")
        self.assertEqual(frozenset({"sbt"}), table.test_runners)
        self.assertEqual(["guards.tsv line 2: unknown setting `bogus`", "guards.tsv line 3: `wait-for` has no value",
                          "guards.tsv line 4: `root-command` takes <program> <argument|-> <why>"], errors)

    def test_a_missing_table_is_said_and_the_defaults_hold(self):
        code, stderr = run("masked-exit-guard", "sbt x | tail", table="/nonexistent/guards.tsv")
        self.assertEqual(0, code)  # no runner watched without a table
        self.assertIn("no guard table at /nonexistent/guards.tsv", stderr)

    def test_a_bad_row_is_printed_and_the_guard_still_denies(self):
        with tempfile.TemporaryDirectory() as work:
            path = os.path.join(work, "guards.tsv")
            with open(path, "w") as handle:
                handle.write("bogus\tx\ntest-runner\tsbt\n")
            code, stderr = run("masked-exit-guard", "sbt x | tail", table=path)
        self.assertEqual(2, code)
        self.assertIn("line 1: unknown setting `bogus`", stderr)

    def test_a_root_checkout_guard_without_a_mode_is_a_usage_error(self):
        done = subprocess.run([sys.executable, os.path.join(ENTRIES, "root-checkout-guard"), "--table", CORE_TABLE],
                              input="{}", capture_output=True, text=True, timeout=30)
        self.assertEqual(64, done.returncode)
        self.assertIn("usage:", done.stderr)


class MemoryFiles:
    """An in-memory disk: the scratch scripts the poll guard may read."""

    def __init__(self, files: Dict[str, str]) -> None:
        self.files = files

    def is_file(self, path: str) -> bool:
        return path in self.files

    def size(self, path: str) -> int:
        return len(self.files[path])

    def read_text(self, path: str) -> str:
        return self.files[path]


class PollReader(unittest.TestCase):
    """The poll guard reads a scratch script through its ScriptFiles and expands its path from the environment it is
    handed (ported from movies' unbounded_poll_guard_files_test.py)."""
    SCRATCH = "/private/tmp/claude-501/s/x/scratchpad"

    def refusal(self, command: str, files: Dict[str, str], env: Dict[str, str]) -> Optional[str]:
        reader = unboundedpoll.Reader("/", MemoryFiles(files), env)
        return unboundedpoll.refusal(command, True, reader, "bin/wait-for", "bin/ci-wait")

    def test_a_scratch_script_is_read_from_the_disk_it_is_given(self):
        path = self.SCRATCH + "/w.sh"
        self.assertIn("has no bound", self.refusal(f"bash {path}", {path: "while true; do sleep 1; done\n"}, {}) or "")
        self.assertIsNone(self.refusal(f"bash {path}", {path: "for i in 1 2; do sleep 1; done\n"}, {}))

    def test_its_path_is_expanded_from_the_environment_handed_in(self):
        path = self.SCRATCH + "/w.sh"
        files = {path: "while true; do sleep 1; done\n"}
        self.assertIsNotNone(self.refusal("bash $SP/w.sh", files, {"SP": self.SCRATCH}))
        self.assertIsNone(self.refusal("bash $SP/w.sh", files, {}))

    def test_a_repository_script_is_never_read(self):
        self.assertIsNone(self.refusal("bash /repo/bin/serve.sh", {"/repo/bin/serve.sh": "while true; do sleep 1; done\n"}, {}))


if __name__ == "__main__":
    unittest.main()
