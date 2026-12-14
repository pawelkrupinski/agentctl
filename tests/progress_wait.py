"""wait_while_progressing: a test's wait that fails on a STALL, never on a slow machine (2026-12-14: a fixed 40 s wall
limit failed a turn that was still running, its record changing, on a starved laptop).

The limit is an IDLE window: it restarts whenever `observe()` returns something different from the last look (a turn
number, in_turn, a verdict count); the wait ends False only after `idle` seconds with no change, or after `cap` in all.
The clock and the sleep are passed in, so the rule is tested without waiting (no agentctl import: pure)."""
import time


def wait_while_progressing(cond, observe, idle, cap=None, clock=time.time, sleep=time.sleep, poll=0.1):
    start = last_change = clock()
    cap = idle * 6 if cap is None else cap
    seen = observe()
    while not cond():
        now = clock()
        if now - last_change >= idle or now - start >= cap:
            return cond()
        sleep(poll)
        looked = observe()
        if looked != seen:
            seen, last_change = looked, clock()
    return True
