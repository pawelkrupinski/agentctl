# agentctl, part `storetoken`: the store token and the vault: where agentctl's credentials come from (the processor's socket, the vault, the GitHub App), and noting a missing one.
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import contextlib
import os
import sys
from typing import Any, Mapping
from agentctl.clock import stopwatch
from agentctl.storeknobs import knob_token_summary
from agentctl.blameknobs import knob_no_secrets
from agentctl.fixerknobs import knob_detached, knob_interactive
from agentctl.core import HOME, token_cache, print_error, on_ci_runner, process_cache, run_cmd
from agentctl.tokenerrors import NoReadAccess, NoToken
from agentctl.ghapp import ghapp_config, ghapp_enabled, ghapp_token
from agentctl.repos import slug
from agentctl.agewords import fmt_age
from agentctl.paths import claude_session_id
from agentctl.tokensocket import TOKEN_SHAPE, hand_token, processor_sock, token_request


def token_ns(o_r: str) -> str:
    return "movies" if o_r.startswith("pawelkrupinski/") else "bitcashier"


SECRETS_FALLBACKS = (os.path.join(HOME, ".local", "bin", "secrets"), "/opt/homebrew/bin/secrets", "/usr/local/bin/secrets")


IN_PROCESSOR = [False]  # the processor serves the socket itself: it must never ask it


_NO_VAULT = [False]  # inside no_vault(): `secrets` is never run, whoever runs this


@contextlib.contextmanager
def no_vault():
    """A block that never runs `secrets` (token() takes the environment and the processor's socket only): the laptop's
    side of `land`, whose submission the sync carries with its own token when this process has none."""
    was, _NO_VAULT[0] = _NO_VAULT[0], True
    try:
        yield
    finally:
        _NO_VAULT[0] = was


def secrets_bin():
    """`secrets` by absolute path: a detached or launchd process has a PATH without it."""
    import shutil
    for c in (shutil.which("secrets"),) + SECRETS_FALLBACKS:
        if c and os.access(c, os.X_OK):
            return c
    return None


def interactive_foreground():
    """Only an interactive, foreground invocation may run `secrets` (it can pop a Touch ID / keychain prompt): a TTY on
    stdin or stderr, AGENTCTL_INTERACTIVE=1, or an agent's own command in its Claude Code session (CLAUDECODE and
    CLAUDE_CODE_SESSION_ID: the session's processes are the ones its vault unlock answers -- 2026-10-30: agents' `land`
    failed NoToken and had to be wrapped in `secrets run <ns> <key> --`). Never the processor, a launchd
    job, or anything agentctl started in the background (spawn_detached marks it AGENTCTL_DETACHED)."""
    if IN_PROCESSOR[0] or _NO_VAULT[0] or knob_no_secrets() or knob_detached():
        return False
    if knob_interactive():
        return True
    if os.environ.get("CLAUDECODE") and claude_session_id():
        return True
    try:
        return sys.stdin.isatty() or sys.stderr.isatty()
    except (ValueError, AttributeError):
        return False


def token_from_processor(o_r: str) -> str | None:
    """Ask the always-on processor (private 0600 socket, same uid) for the token it holds. None when it is not there."""
    if IN_PROCESSOR[0] or token_ns(o_r) != "movies":
        return None
    try:
        path = processor_sock()
        if not os.path.exists(path):
            return None
        tok = token_request(path)
        return tok if TOKEN_SHAPE.fullmatch(tok) else None
    except (Exception, SystemExit):
        return None


def seed_processor(tok: str) -> None:
    """A token this process just read from the vault goes to the processor too when it listens and holds none (THE
    TOKEN HAND-OFF): any command allowed to run `secrets` -- an agent's ci-why or inbox in its Claude Code session, not
    only `land status` -- re-seeds a processor a restart left tokenless (2026-11-15: tokenless 16:58-18:36). Never
    fatal, never in the processor itself."""
    if IN_PROCESSOR[0]:
        return
    try:
        path = processor_sock()
        if os.path.exists(path):
            hand_token(path, tok)
    except (Exception, SystemExit) as e:
        print_error(f"the processor was not handed the token ({str(e)[:160]})")


def red_read_token(o_r: str) -> None:
    """None when o_r can be read (movies, off ci-runner, or the reader App configured: forge_env takes its token);
    NoReadAccess when ci-runner has no reader App."""
    if token_ns(o_r) == "movies" or not on_ci_runner():
        return None
    if ghapp_enabled() and ghapp_config("reader"):
        return None
    raise NoReadAccess(f"agentctl: no read access to {o_r} (needs the agentctl-reader App: "
                       "AGENTCTL_IDENTITY=github-app and AGENTCTL_GITHUB_READER_APP_ID/_KEY_FILE)")


def store_credential(o_r: str) -> bool:
    """Movies' credential is the agentctl STORE TOKEN (`agentctl store token issue`): carried in $AGENTCTL_STORE_TOKEN,
    kept in the vault as bitcashier/AGENTCTL_STORE_TOKEN. gh reads GitHub with its own auth."""
    return token_ns(o_r) == "movies"


def token_env_name(o_r: str) -> str:
    """The environment variable o_r's credential travels in (to a detached child, a fixer, the processor)."""
    return "AGENTCTL_STORE_TOKEN" if store_credential(o_r) else "GH_TOKEN"


def token_vault_key(o_r: str) -> tuple[str, str]:
    """(vault namespace, key) of o_r's credential: the store token (only movies has one; the other repos are read
    with gh's own auth)."""
    return ("bitcashier", "AGENTCTL_STORE_TOKEN")


def vault_token(o_r: Any, why: Any) -> Any:
    """(the store token `secrets get` answers, else "") and `why` with what went wrong appended: not an interactive
    foreground run (it would prompt), no `secrets` command, a keychain prompt nobody answered, a locked vault. A token
    read re-seeds the processor (it held none: asked just before)."""
    sec = secrets_bin()
    interactive = interactive_foreground()
    refusal = vault_refusal(interactive, sec, why)
    if refusal:
        return "", refusal
    namespace, key = token_vault_key(o_r)
    try:
        r = run_cmd([str(sec), "get", namespace, key], timeout=120)  # a keychain prompt loop: bounded
        tok, why = vault_answer(r.returncode, r.stdout, why, namespace)
    except OSError as e:
        tok, why = "", vault_locked(why + f"; secrets: {e.strerror}", namespace)
    if tok:
        seed_processor(tok)
    return tok, why


def vault_refusal(interactive: bool, sec: str | None, why: str) -> str | None:
    """`why` with the reason `secrets` is not tried: not an interactive foreground run, or no `secrets` command; None when it may run."""
    if not interactive:
        return why + "; not an interactive foreground run, so `secrets` is not tried (it would prompt)"
    if not sec:
        return why + "; no `secrets` command found"
    return None


def vault_answer(returncode: int, stdout: str, why: str, namespace: str) -> tuple[str, str]:
    """(the token `secrets get` printed, `why` extended by what it answered): its stdout on exit 0 else "" (and, on a
    timeout's 124, the unanswered prompt; with no token, the locked vault)."""
    tok = stdout.strip() if returncode == 0 else ""
    if returncode == 124:
        why += "; `secrets get` did not answer in 120 s (a keychain prompt nobody answered?)"
    return tok, why if tok else vault_locked(why, namespace)


def vault_locked(why: str, namespace: str) -> str:
    """`why` and the vault's being locked for this process."""
    return why + "; the vault is locked for this process (its session ended, or `! secrets unlock " + namespace + "`)"


def fetch_token(o_r: Any, ns: Any) -> Any:
    """The token of namespace ns from the processor's socket, else the vault; none: said missing, and NoToken."""
    tok = token_from_processor(o_r)
    why = "the waiting processor holds none"
    if not tok:
        tok, why = vault_token(o_r, why)
    if not tok:
        token_missing(ns, why)
        raise NoToken(f"agentctl: could not read the {'/'.join(token_vault_key(o_r))} token ({why})")
    return tok


def token(o_r: str) -> str:
    """ONE credential path for every agentctl process: the environment, then the processor's socket, then `secrets`
    (absolute path). No source: NoToken naming the cause, and one inbox entry. On ci-runner a repo other than movies
    is read with the reader App alone (red_read_token)."""
    red_read_token(o_r)
    if os.environ.get("GH_TOKEN") and not store_credential(o_r):  # a gh token is never the store's
        return os.environ["GH_TOKEN"]
    if not store_credential(o_r):  # read with gh's own auth: agentctl holds no credential of its own for it
        raise NoToken(f"agentctl: no token for {o_r} (gh reads it with its own auth)")
    ns = token_ns(o_r)
    if ns == "movies" and os.environ.get(token_env_name(o_r)):  # a token the environment already carries
        if _token_missing:
            token_back(ns)
        return os.environ[token_env_name(o_r)]
    if ns not in token_cache:
        token_cache[ns] = fetch_token(o_r, ns)
        token_back(ns)
    return token_cache[ns]


def take_token_notes() -> list[tuple[str, str]]:
    """THE MISSING TOKEN'S NOTES, pulled (no callback wired into this module): each namespace whose token went missing,
    or is still missing at a summary, since the last take, with why -- once each. The tick and the end of a command
    (cli) hand them to recovery's token_unavailable_note with the process's store."""
    return [(ns, m.pop("note")) for ns, m in _token_missing.items() if "note" in m]


_token_missing = process_cache({})  # ns -> {"since", "reads", "said" (stopwatches), "note"}


def token_missing(ns: str, why: str) -> str | None:
    """A failed token read: said (and its note left for take_token_notes) on the transition to missing, then a summary at most every
    TOKEN_MISSING_SUMMARY s ($AGENTCTL_TOKEN_SUMMARY), both elapsed times measured on stopwatches (no clock is read).
    Returns the line said, or None."""
    m = _token_missing.get(ns)
    if m is None:
        _token_missing[ns] = {"since": stopwatch(), "reads": 1, "said": stopwatch(), "note": why}
        line = f"the {ns} token is missing ({why}); said again only as a summary every " \
               f"{knob_token_summary() / 60:.0f} min"
    else:
        m["reads"] += 1
        if m["said"].elapsed() < knob_token_summary():
            return None
        line = f"the {ns} token is still missing: {m['reads']} read(s) failed in the " \
               f"{fmt_age(m['since'].elapsed())} since it went ({why})"
        m["said"], m["note"] = stopwatch(), why  # the condition again, in case the first note could not be written
    if not interactive_foreground():  # a foreground command prints its NoToken itself: the log is the long-lived ones'
        print_error(line)
    return line


def token_back(ns: str) -> None:
    """The token is there again: said once, when it had been missing."""
    m = _token_missing.pop(ns, None)
    if m:
        print_error(f"the {ns} token is back ({m['reads']} read(s) failed while it was missing)")


def detached_env(repo: str) -> dict[str, str]:
    """token_env for the repo at path `repo` (os.environ when it names no forge)."""
    try:
        return token_env(slug(repo))
    except (Exception, SystemExit):
        return dict(os.environ)


def token_env(o_r: str, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """env (default os.environ) plus o_r's credential, for a DETACHED child: once its parent exits the vault no longer
    answers it, so it is handed the credential now (in its environment, never on a command line or on disk): the repo's
    App token on ci-runner, else the store token this process holds (never a vault prompt here). gh reads GitHub with
    its own auth."""
    env = dict(os.environ if env is None else env)
    if ghapp_enabled():
        try:
            env["GH_TOKEN"] = str(ghapp_token(o_r))
        except (Exception, SystemExit) as e:
            print_error(f"no GitHub App token for {o_r} ({str(e)[:160]}); the command runs on its own auth")
    elif store_credential(o_r):
        with no_vault():
            try:
                env[token_env_name(o_r)] = token(o_r)
            except (Exception, SystemExit) as e:
                print_error(f"no token for {o_r} ({str(e)[:160]}); the command runs on its own auth")
    return env


def vault_vl_token() -> str | None:
    """The vault's movies AGENTCTL_VL_TOKEN, only where `secrets` may run (an interactive or agent-session command: it can
    prompt) and never through argv; None otherwise."""
    binary = secrets_bin()
    interactive = interactive_foreground()
    if not secrets_runnable(interactive, binary):
        return None
    r = run_cmd([str(binary), "get", "movies", "AGENTCTL_VL_TOKEN"], timeout=20)
    return vault_vl_answer(r.returncode, r.stdout)


def secrets_runnable(interactive: bool, binary: str | None) -> bool:
    """`secrets` may run: an interactive foreground run that found the command."""
    return bool(interactive and binary)


def vault_vl_answer(returncode: int, stdout: str) -> str | None:
    """The token `secrets get` printed (None when it failed)."""
    return str(stdout) if returncode == 0 else None
