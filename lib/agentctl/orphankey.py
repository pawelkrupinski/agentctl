# agentctl, part `orphankey`: the orphan's identity across rebases: its commits' patch-ids
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Optional
from agentctl.procrunner import process_runner
from agentctl.core import remote
from agentctl.texthash import hashlib_sha1
from agentctl.onmain import landed_state


def orphan_key(repo: str, wt: str) -> tuple[Any, Optional[str]]:
    """The change's identity across rebases: its commits' patch-ids (not HEAD, which every rebase moves)."""
    main = f"refs/remotes/{remote()}/main"
    plus = list(landed_state(wt, main, "HEAD").left)  # landed by patch or by content: not the orphan's (unknown: none)
    ids = []
    for sha in plus:  # bytes: a commit may carry binary content
        show = process_runner().run(["git", "-C", wt, "show", sha], capture_output=True, timeout=60).stdout
        r = process_runner().run(["git", "patch-id", "--stable"], input=show, capture_output=True, timeout=60)
        ids.append((r.stdout.decode(errors="replace").split() or [sha])[0])
    return plus, hashlib_sha1("\n".join(sorted(ids)))[:16] if ids else None
