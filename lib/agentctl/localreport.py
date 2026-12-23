# agentctl, part `localreport`: ci-why's local checks (pre-push on plain main): stale, or red
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Optional
from agentctl.core import remote
from agentctl.workflows import LOCAL_FLOW
from agentctl.repos import scan_repo_for
from agentctl.redunits import local_red, local_stale, local_units
from agentctl.reportholders import ReportHolders


class LocalReport:
    """The local checks of the repository ci-why reads: repo is the checkout scanned, stale the main it was last
    recorded red on when that is behind."""

    def __init__(self, o_r: str, repo: Optional[str], now: float) -> None:
        self.now = now
        self.repo = scan_repo_for(o_r, repo)
        self.stale = local_stale(self.repo)

    def render(self, holders: ReportHolders) -> tuple[list[str], list[str]]:
        """(the report's lines, each row's word for the one-line summary)."""
        out: list[str] = []
        parts: list[str] = []
        lus = local_units(self.repo, self.now)
        local = list(holders.units_of.get((LOCAL_FLOW, (lus or [{"run": {}}])[0]["run"].get("databaseId")), []))
        if self.stale:
            out.append(f"{LOCAL_FLOW}: stale, rechecking (recorded on {str(local_red().get('main'))[:10]}; "
                       f"{remote()}/main is {self.stale[:10]} now)")
            parts.append("local → stale, rechecking")
        if not local:
            return out, parts
        main = str(local_red().get("main"))[:10]
        out.append(f"{LOCAL_FLOW}: RED on plain {remote()}/main {main} ({', '.join(u['job'] for u in local)}: "
                   "pre-push fails there without any change) -- claim: `agentctl red claim local`")
        out += holders.holder_lines(LOCAL_FLOW, local[0]["run"])
        out += [f"  [{u['job']}] {u['line'][:160]}" for u in local]
        parts.append(f"local checks → {holders.short_of(LOCAL_FLOW, local[0]['run'])}")
        return out, parts
