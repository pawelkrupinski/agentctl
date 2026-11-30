# agentctl, part `fixerspawn`: starting a fixer's detached wrapper: its record written, its process started
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
from typing import Any
from agentctl.statefile import write_json
from agentctl.core import spawn_tool
from agentctl.procs import process_start


def spawn_fixer(repo: str, d: str, rec_path: str, rec: dict[str, Any], wt: str, env: dict[str, str]) -> Any:
    """A background `red fixer` in wt for the record at rec_path (written before and, with its pid, after), its
    stderr and stdout appended to d/fixer.log. The process."""
    write_json(rec_path, rec)
    p = spawn_tool(["red", "fixer", "--repo", repo, "--record", rec_path], os.path.join(d, "fixer.log"), cwd=wt, env=env)
    rec.update(pid=p.pid, process_start=process_start(p.pid))
    write_json(rec_path, rec)
    return p
