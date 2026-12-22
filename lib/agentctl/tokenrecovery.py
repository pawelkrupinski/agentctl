# agentctl, part `tokenrecovery`: the missing store tokens' notes and the repositories the host cannot read reds of
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from typing import Any, Sequence
from agentctl.core import print_error
from agentctl.storetoken import no_vault, take_token_notes, token_vault_key
from agentctl.conditions import open_condition, run_probe
from agentctl.recoveryprobes import probe_red_read, probe_token
from agentctl.ports import InboxSink, ItemStore


def token_unavailable_note(ns: str, why: str, store: Any, *, inbox: InboxSink) -> None:
    """No source had the token: ONE condition per spell (UNKNOWN in the inbox), cleared by the token probe -- the
    processor holds one again -- with its entry acked. The remote store's own call needs this very token: its read
    fails again, which only leaves a note for a later take (storetoken.take_token_notes), so this never recurses."""
    if ns != "movies":
        return
    try:
        with no_vault():  # the note's own store call never prompts for the token it notes missing
            open_condition("UNKNOWN", f"UNKNOWN: token unavailable ({why}): run `secrets unlock {token_vault_key('pawelkrupinski/movies')[0]}` in any session (the store token's vault); the "
                                      "next land or `land status` re-seeds the processor",
                           run_probe(probe_token, {"ns": ns}), [], key=f"token-{ns}", command="token", exit_code=2,
                           store=store, inbox=inbox)
    except (Exception, SystemExit) as e:
        print_error(f"token: could not note the missing token ({str(e)[:120]})")


def note_missing_tokens(store: Any, *, inbox: InboxSink) -> None:
    """The missing tokens' notes this process left since the last take (every tick's recovery step, and the end of
    every command: cli), each a condition in store."""
    for ns, why in take_token_notes():
        token_unavailable_note(ns, why, store, inbox=inbox)


def red_no_read_access(repos: Sequence[str], store: ItemStore, *, inbox: InboxSink):
    """ONE condition while ci-runner cannot read the other watched repos: cleared by the red_read probe (the reader App
    configured on the host, and their runs read)."""
    return open_condition("UNKNOWN", f"NO READ ACCESS: {', '.join(repos)}: the reconciler cannot read their runs -- "
                                     "the lander App is push-only on movies (needs the agentctl-reader App); their "
                                     "reds are not watched until then",
                          run_probe(probe_red_read, {"repos": list(repos)}), [], key="red-read-access", command="red",
                          exit_code=2, store=store, inbox=inbox)
