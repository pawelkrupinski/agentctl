# agentctl, part `landcleared`: passing checks clear main's known red
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.core import git, print_error, remote
from agentctl.paths import reds_dir
from agentctl.hookoutput import check_passes
from agentctl.redunits import local_red
from agentctl.localleftovers import local_cleared
from agentctl.localrecord import note_local_red
from agentctl.ports import InboxSink


def clear_local_red(repo: str, out: str, now: float, *, inbox: InboxSink) -> None:
    """Passing checks clear main's known red (and release it)."""
    if not os.path.exists(reds_dir("local.json")):
        return
    main_ = git(repo, "rev-parse", f"{remote()}/main").strip()
    had = bool(local_red().get("checks"))
    note_local_red(main_, {}, check_passes(out), now)
    if had and not os.path.exists(reds_dir("local.json")):
        try:
            local_cleared(repo, main_, now, inbox=inbox)
        except (Exception, SystemExit) as e:
            print_error(f"local red cleared, but releasing it failed ({str(e)[:120]})")
