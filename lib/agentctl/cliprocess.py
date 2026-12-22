# agentctl, part `cliprocess`: what a process wires about its own store and clock around a command: the command's store (bounded for a command someone waits on), the clock it wires and the inbox writer it builds, and the command's run inside its inbox entry
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import argparse
from functools import partial
from typing import Any
from agentctl.clock import Clock, wire_clock
from agentctl.actors import process_actor
from agentctl.inboxentry import InboxWriter
from agentctl.conditions import condition_guarded
from agentctl.store import CurrentStore
from agentctl.processstore import StoreWait, process_store
from agentctl.alerts import alert_write
from agentctl.inbox import inbox_command, with_inbox
from agentctl.clihandler import Handler
from agentctl.tokenrecovery import note_missing_tokens


def waited_on(args: list[str]) -> bool:
    """A command someone waits on at a terminal (`status`, `land status`): its store calls are bounded and never
    retried (processstore StoreWait.WAITED_ON); `status --line` reads no store at all."""
    words = [w for w in args if not w.startswith("-")]
    return words[:1] == ["status"] or words[:2] == ["land", "status"]


def store_wait(args: list[str]) -> StoreWait:
    """How the command `args` names rides out a store that does not answer: a command someone waits on fails fast
    (waited_on); `land --until-done`, which waits for its verdict and whose crash strands a landing, waits out an
    outage, saying so each pass (2026-12-22: crashed twice in a day on a tunnel blip); the rest retry for seconds (a
    plain `land` then keeps its change in the outbox: QUEUED-LOCAL)."""
    words = [w for w in args if not w.startswith("-")]
    if waited_on(args):
        return StoreWait.WAITED_ON
    return StoreWait.OUTAGE if words[:1] == ["land"] and "--until-done" in args else StoreWait.USUAL


def command_store(args: list[str], clock: Clock) -> CurrentStore:
    """The process's store for the command `args` names, acting as that command's actor."""
    return CurrentStore(partial(process_store, wait=store_wait(args), sleep=clock.sleep), clock.time,
                        actor=process_actor(args))


def process_inbox(clock: Clock, store: Any) -> InboxWriter:
    """THE PROCESS'S INBOX WRITER: its entries routed and merged by the alert model in `store` (alert_write), behind the
    condition rule (condition_guarded), stamped by `clock`. The one main's context carries; a test builds its own."""
    return InboxWriter(condition_guarded(lambda rec: alert_write(rec, store)), clock.time)


def wire_collaborators(clock: Clock, store: Any) -> InboxWriter:
    """The process's clock, wired with main's (at import, the wall's, for a use before any main), and the process's
    inbox writer over it and the store, which main's context carries and hands down (no locator keeps it)."""
    wire_clock(clock)
    return process_inbox(clock, store)


wire_collaborators(Clock(), CurrentStore(process_store, Clock().time))


def run_command(a: argparse.Namespace, handler: Handler, store: Any, *, inbox: InboxWriter) -> Any:
    """Runs the command's handler, inside its inbox entry when it has one; what a missing token left to note is a
    condition, noted in the command's store."""
    command = inbox_command(a)
    try:
        return with_inbox(command, handler, a, inbox=inbox) if command else handler(a)
    finally:
        note_missing_tokens(store, inbox=inbox)
