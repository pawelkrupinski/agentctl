# agentctl, part `localbaselineout`: the hook's output on plain main, kept for the hook's known-red baseline
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from agentctl.statefile import mtime, read_text_or, unlink_file
from agentctl.clock import wall_epoch
from agentctl.paths import reds_dir


def write_baseline_out(main: str, out: str | None) -> None:
    """reds/baseline-out/<main>: the hook's output on plain main (appended to a run for other paths on the same main),
    for the hook's known-red baseline; files older than 3 days go."""
    d = reds_dir("baseline-out")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, main)
    old = read_text_or(path, "")
    if not old.startswith(f"pre-push baseline {main}\n"):
        old = f"pre-push baseline {main}\n"
    tmp = f"{path}.{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(old + (out or "") + ("" if (out or "").endswith("\n") else "\n"))
    os.replace(tmp, path)
    for name in os.listdir(d):
        p = os.path.join(d, name)
        modified = mtime(p)  # 0.0 when it is already gone
        if modified and wall_epoch() - modified > 3 * 86400:
            unlink_file(p)
