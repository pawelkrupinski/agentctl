# agentctl, part `cliparserland`: `land`'s argument parser
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.timefmt import argparse, parse_duration
from agentctl.cliops import Subparsers
from agentctl.landqueued import LAND_SUBCOMMANDS


def add_land(sub: Subparsers) -> None:
    ld = sub.add_parser("land", help="fetch, rebase onto origin/main, prepush-check, push (hook runs), verify: LANDED <sha>",
                        description=LAND_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ld.add_argument("lcmd", nargs="?", choices=sorted(LAND_SUBCOMMANDS), metavar="status|hold|release|cancel",
                    help="the queue instead of a land: status (the changes, the batch, the gate), hold / release (take "
                         "no batch until release or the hold's expiry, on ci-runner's store), cancel <id>")
    ld.add_argument("entry", nargs="?", help="cancel, status: the change's id (a unique part of it); status <entry> prints that one change, open or decided, with its verdict")
    ld.add_argument("--for", dest="hold_for", type=float, metavar="MIN",
                    help="hold: minutes until the hold expires by itself (default 240, at most 1440)")
    ld.add_argument("--why", dest="hold_why", help="hold: the reason, shown on the status line and page")
    ld.add_argument("--owner", action="store_true",
                    help="cancel: the owner cancels a change that is not this worktree's or session's (refused otherwise)")
    ld.add_argument("--repo", help="checkout to land from (default: cwd)")
    ld.add_argument("--branch", help="local branch to land (default: the checked-out HEAD)")
    ld.add_argument("--stash", action="store_true", help="set uncommitted changes aside in a NAMED stash and restore them after")
    ld.add_argument("--release-hold", action="store_true",
                    help="land commits that carry a `Hold: <why>` trailer (only on the owner's go; refused otherwise)")
    ld.add_argument("--no-watch", action="store_true", help="exit at LANDED instead of watching Main and the convergence")
    ld.add_argument("--follow", action="store_true",
                    help="movies: run the checks here and stay until it lands, then watch (default: QUEUED at once; "
                         "the checks run in the waiting processor and every verdict goes to `agentctl inbox`)")
    ld.add_argument("--no-fast-precheck", action="store_true",
                    help="movies: start no scripts/land-precheck beside the queue (default: it runs alongside, and a "
                         "refusal cancels the queued change with NOT LANDED in the inbox)")
    lp = sub.add_parser("land-precheck", help=argparse.SUPPRESS)  # land's detached fast precheck (queuesubmit.py)
    lp.add_argument("entry")
    lp.add_argument("--repo", required=True)
    lp.add_argument("--base", required=True)
    lp.add_argument("--head", required=True)
    ld.add_argument("--no-batch", action="store_true",
                    help="movies: check this change alone, never in a backlog batch with other queued changes")
    ld.add_argument("--until-done", action="store_true",
                    help="movies agents' ending: submit (or resume this worktree's entry at HEAD), wait for the verdict, "
                         "then NOT LANDED + the next command (exit 1), or prove every local commit on origin/main, "
                         "remove the clean worktree and its branch: DONE <sha> ... worktree removed (exit 0); "
                         "3 landed but kept, 2 the deadline")
    ld.add_argument("--deadline", type=parse_duration, metavar="DUR",
                    help="--until-done: give up waiting after DUR (90s, 30m, 3h; default 4h); called again, it resumes")
    ld.add_argument("--keep-worktree", action="store_true",
                    help="after WATCH OK, keep the worktree land ran from (default: closed when proven merged and clean)")


LAND_HELP = """Land the current commit(s) on origin/main, safely, in one command.
MOVIES (the reconciler, ~/bin/AGENTCTL.md "land"): fetch -> rebase onto origin/main -> prepush-check (the squash
guard) -> a queued change item, its commits pushed to refs/heads/land/<id> -> `QUEUED <id> (<sha>)` at once: END YOUR
TURN. The processor's tick checks it in a check tree (an executor holding check/<id>, within the governor; on ci-runner
under pressure), pushes it under the land/<repo> lease -> LANDED and a watch item (Main and the convergence for the sha:
WATCH OK / RED / UNKNOWN); main red and the change must wait (a production path, no Fixes-Red: for the red run):
WAITING, landed with the batch checked once at green. Every verdict goes to `agentctl inbox`, naming your worktree.
--UNTIL-DONE (movies agents' last step, run in the background): submit -- or resume this worktree's entry at HEAD, never
queued twice -- the fast precheck in the foreground, wait for the verdict (--deadline, default 4h), then: NOT LANDED:
<why> + `next: <command>` (exit 1); LANDED, every local commit's patch on origin/main and the worktree clean and this
agent's own -> worktree and branch removed, `DONE <sha> ... worktree removed` (exit 0); landed but kept (dirty,
foreign, root, unproven) exit 3; the deadline exit 2 (call it again to resume).
THE FAST PRECHECK: a repo with an executable scripts/land-precheck (movies) has it run beside the queue, never before
QUEUED; a refusal cancels the queued change with `NOT LANDED: the fast precheck refused <id>` in the inbox, minutes
before the landing check would say it. --no-fast-precheck starts none.
IN-PROCESS (--follow, --no-watch, AGENTCTL_QUEUE=0; other repos always; a red fixer queues and waits): the checks here
(movies: the hook's dry run --range origin/main..<sha>), then under the land/<repo> lease fetch, push (the repo's
pre-push hook runs, reusing the dry run's pass), on a race refetch, rebase and retry up to 3 times, verify with
merge-base / git cherry: `LANDED <sha>` or `NOT LANDED: <exact reason>` (red gate: + the ci-why summary). --follow then
waits for a WAITING change's batch and watches in-process; --no-watch exits at LANDED.
Never passes --no-verify and refuses to run with PREPUSH_SKIP set. Refuses a dirty tree unless --stash (a named stash,
restored afterwards, found by its sha -- the stash list is shared by every worktree).
Exit: 0 queued / landed (and watched green), 1 not landed, 2 landed but the watch could not tell, 3 landed and main's CI
RED."""
