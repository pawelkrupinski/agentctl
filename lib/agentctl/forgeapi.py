# agentctl, part `forgeapi`: the forge's api reads
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import subprocess
import urllib.parse
from typing import Any, Mapping
from agentctl.procrunner import process_runner
from agentctl.escalationtable import re
from agentctl.govpool import contextlib, json
from agentctl.statefile import read_record, write_json
from agentctl.timefmt import parse_time
from agentctl.storeknobs import knob_gh_cli
from agentctl.ghtally import gh_tally, gh_tally_shape
from agentctl.netretry import net_run
from agentctl.paths import state_root
from agentctl.ghapp import ghapp_enabled, ghapp_token


# ---------------------------------------------------------------- forge: the read side
# Every run list, run view, failed log, artifact, dispatch, cancel and actions-API read goes through the functions below:
#   gh_json / forge_argv / forge_env    the CLI: GH_CLI (gh's own auth: $GH_TOKEN or `gh auth login`; on ci-runner the
#                                       repo's App installation token, ghapp.py)
#   api                                 `gh api` under repos/<o_r>/
#   forge_branches / forge_branch_sha / forge_delete_branch / forge_actions_runs / forge_actions_run /
#   forge_release_asset / forge_run_url
#                                       the calls whose answers are folded into agentctl's run record (run_record)
# The push remote is core's remote(); the landing identity on ci-runner is ghapp.py's (github-app).
GH_CLI = knob_gh_cli()  # the GitHub CLI


def forge_env(o_r: Any, env: Any = None, kind: str | None = None) -> dict[str, str]:
    """The CLI's environment: gh's own auth ($GH_TOKEN as set, else `gh auth login`'s; on ci-runner the repo's App
    installation token), and never a prompt or an update check. Every call is one gh process (or, with `env`, a token
    handed to a child process: kind "token handoff"), tallied against its caller (gh_tally) as `kind` (what it runs)."""
    gh_tally(kind, o_r=o_r)
    env = dict(os.environ if env is None else env)
    env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1")
    if ghapp_enabled():  # ci-runner: the repo's App installation token (ghapp.py), never a person's
        env["GH_TOKEN"] = ghapp_token(o_r)
    return env


# -- `gh api` as api()'s GitHub side
class ForgeHTTPError(RuntimeError):
    """`gh api` refused: its stderr (gh names the status there: `HTTP 404`)."""


# CONDITIONAL GETS (simplification-2026-10-31 item 4): every agent and the runners page share one 5,000-an-hour budget,
# and a GET GitHub answers 304 Not Modified to (If-None-Match: the ETag it sent last) costs none of it. Every GET keeps
# its last answer and ETag under <cache>/etag/; an unchanged resource is read from there.
def etag_path(url: str) -> str:
    import hashlib
    return state_root("etag", hashlib.sha1(url.encode()).hexdigest() + ".json")


def _split_response(text: str) -> tuple[int | None, dict[str, str], str]:
    """(status code, {header lower: value}, body) of `gh api -i` output."""
    head, _, body = text.replace("\r\n", "\n").partition("\n\n")
    lines = head.splitlines()
    m = re.match(r"HTTP/\S+ (\d+)", lines[0]) if lines else None
    hdrs = {k.strip().lower(): v.strip() for k, _, v in (l.partition(":") for l in lines[1:]) if k}
    return (int(m.group(1)) if m else None), hdrs, body


def _gh_api_run(method: str, path: str, argv: list[str], env: dict[str, str],
                body: object) -> subprocess.CompletedProcess[Any]:
    """One `gh api` run: a GET tried again through a blip (net_run); a mutation never is -- it may have been done
    before the line broke."""
    kw: dict[str, Any] = dict(capture_output=True, text=True, env=env, timeout=API_TIMEOUT,
                              input=json.dumps(body) if body is not None else None)
    return net_run(f"gh api GET {gh_tally_shape(path)}", argv, **kw) if method == "GET" else process_runner().run(argv, **kw)


def _gh_api_argv(method: str, url: str, cached: Any, body: object) -> list[str]:
    """`gh api`'s argv: a GET asks with its cached ETag (and wants the headers), a body is read from stdin."""
    argv = [GH_CLI, "api", "-X", method, "-H", "Accept: application/vnd.github+json", url]
    if method == "GET":
        argv[2:2] = ["-i"] + (["-H", f"If-None-Match: {cached['etag']}"] if cached and cached.get("etag") else [])
    if body is not None:
        argv += ["--input", "-"]
    return argv


def _gh_api_read(url: str, r: subprocess.CompletedProcess[Any], cached: Any) -> Any:
    """A GET's answer: the cache's on a 304, else the body, kept with its ETag."""
    status, hdrs, text = _split_response(r.stdout)
    if status == 304 and cached is not None:
        gh_tally(free=True)
        return cached.get("body")
    if r.returncode != 0:
        raise ForgeHTTPError(f"gh api GET {url}: {(r.stderr or text or r.stdout).strip()[:300]}")
    out = json.loads(text) if text.strip() else None
    if hdrs.get("etag"):
        with contextlib.suppress(OSError):
            write_json(etag_path(url), {"etag": hdrs["etag"], "body": out})
    return out


def gh_api_once(o_r: str, method: str, path: str, params: Mapping[str, object] | None = None, body: object = None):
    url = f"repos/{o_r}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    cached = read_record(etag_path(url)) if method == "GET" else None
    argv = _gh_api_argv(method, url, cached, body)
    env = forge_env(o_r, kind=f"api {method} {gh_tally_shape(path)}")
    r = _gh_api_run(method, path, argv, env, body)
    if method == "GET":
        return _gh_api_read(url, r, cached)
    if r.returncode != 0:
        raise ForgeHTTPError(f"gh api {method} {url}: {(r.stderr or r.stdout).strip()[:300]}")
    return json.loads(r.stdout) if r.stdout.strip() else None


def forge_commit_time(o_r: Any, sha: Any) -> Any:
    c = api(o_r, "GET", f"commits/{sha}") or {}
    date = ((c.get("commit") or {}).get("committer") or {}).get("date")
    if not isinstance(date, str):
        raise ForgeHTTPError(f"commits/{sha}: no committer date")
    return parse_time(date)


def api(o_r: str, method: str, path: str, params: Mapping[str, object] | None = None, body: object = None):
    """GitHub's REST API under repos/<o_r>/, through `gh api` (forge.py)."""
    return gh_api_once(o_r, method, path, params, body)


API_TIMEOUT = 60


def forge_release_asset(o_r: str, tag: str, name: str) -> bytes:
    """A release asset's bytes."""
    r = process_runner().run([GH_CLI, "release", "download", tag, "-p", name, "-O", "-", "-R", o_r], capture_output=True,
                       env=forge_env(o_r), timeout=60)
    if r.returncode != 0:
        raise ForgeHTTPError(f"gh release download {tag} {name}: {r.stderr.decode(errors='replace').strip()[:200]}")
    return bytes(r.stdout)
