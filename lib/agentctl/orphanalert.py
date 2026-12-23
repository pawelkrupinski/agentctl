# agentctl, part `orphanalert`: what an orphan pass tells a person: the submit alert and UNLANDED ORPHAN
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from functools import partial
from typing import Any, Optional
import re
from agentctl.timefmt import iso_at
from agentctl.core import branch_of, git, remote
from agentctl.paths import tilde
from agentctl.conditions import open_condition, run_probe
from agentctl.orphanreleased import probe_orphan_landed
from agentctl.ports import InboxSink


def orphan_submitted_alert(wt: str, commits: Any, msg: Any, *, inbox: InboxSink) -> None:
    """ORPHAN SUBMITTED, an owner alert: recovery put somebody's work into the queue -- say which, so it can be stopped."""
    subjects = [f"{c[:10]} {git(wt, 'log', '-1', '--format=%s', c, check=False).stdout.strip()[:80]}" for c in commits[:5]]
    more = f" (+{len(commits) - 5} more)" if len(commits) > 5 else ""
    inbox.write("maintain", f"ORPHAN SUBMITTED: {tilde(wt)} (branch {branch_of(wt) or 'detached'}): "
                            f"{len(commits)} commit(s) queued by orphan duty -- {'; '.join(subjects)}{more}. {msg}. "
                            "Stop it with `agentctl land cancel <id>` and `agentctl park <worktree> --reason ...`",
                [], [], 0, cwd=wt, item=f"orphan:{tilde(wt)}")


def orphan_escalate(store: Any, repo: str, wt: str, name: str, commits: Any, key: str, rec: dict[str, Any],
                    verdict: Optional[str], *, inbox: InboxSink) -> list[str]:
    text = (f"UNLANDED ORPHAN: {tilde(wt)}: {len(commits)} commit(s) not on {remote()}/main, its author "
            f"gone, still not landed after a {rec['actions'][-1]['what']} ({verdict or 'never landed'}) -- land it, "
            "hand it to an agent, park it (`agentctl park <worktree> --reason ...`), or drop it")
    c = open_condition("UNLANDED_ORPHAN", text, run_probe(partial(probe_orphan_landed, store=store), {"worktree": wt, "key": key, "repo": repo}),
                       [], key=re.sub(r"[^\w.-]+", "_", f"orphan-{name}"), command="maintain", cwd=wt, store=store, inbox=inbox)
    rec["escalated"] = iso_at(store.clock()) if c else None
    return [f"orphan {name}: escalated UNLANDED ORPHAN" if c else f"orphan {name}: cleared"]


def orphan_fixer_told(wt: str, name: str, verdict: Optional[str], *, inbox: InboxSink) -> None:
    """ORPHAN FIXER DISPATCHED, to the inbox: which worktree, which session (`claude agents`), the verdict it was told."""
    inbox.write("maintain", f"ORPHAN FIXER DISPATCHED: {tilde(wt)} -> fixer session 'orphan · {name}' "
                            f"(`claude agents`): {str(verdict or '')[:200]}", [], [], 0, cwd=wt)
