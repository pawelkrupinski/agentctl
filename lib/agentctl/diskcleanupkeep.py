# agentctl, part `diskcleanupkeep`: the upkeep's disk cleanup step: the host read once, the age rules applied, the due cleaners run within the pass's budget, their stamps kept, said in lines
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

import os
import sys
from typing import Callable, Sequence
from agentctl.clock import Stopwatch, stopwatch, wall_epoch
from agentctl.diskclean import (COMMAND_TIMEOUT, DAY, AgeRule, CleanableDisk, CommandRule, Host, age_rule_line, age_rules,
                                command_line, command_rules, due_commands, plan_age_rule)
from agentctl.diskcleanfiles import DiskOnHost
from agentctl.govknobs import knob_disk_clean, knob_disk_path
from agentctl.paths import state_root
from agentctl.procrunner import ProcessRunner
from agentctl.statefile import read_record, write_json
from agentctl.core import HOME
from agentctl.storeknobs import knob_scratch
from agentctl.testtmp import user_temp_dir

DISK_CLEAN_BUDGET = 1500  # s one pass's cleaners may take in all: a cleaner is not started past it, and one started is bounded by what is left

DiskFactory = Callable[[ProcessRunner], CleanableDisk]  # what the upkeep is handed to reach the disk: the real one, or a test's fake


def host_disk(runner: ProcessRunner) -> CleanableDisk:
    return DiskOnHost(runner, knob_disk_path() or HOME)


def this_host() -> Host:
    """This process's host facts, read once per pass; its own Claude scratchpad ($AGENTCTL_SCRATCH) is never deleted."""
    scratch = knob_scratch()
    keep = (os.path.dirname(os.path.normpath(scratch)),) if scratch else ()
    return Host(sys.platform, HOME, os.getuid(), os.path.normpath(user_temp_dir()), keep)


def clean_by_age(disk: CleanableDisk, rule: AgeRule, now: float, host: Host) -> str:
    """One age rule: the root listed, the plan made, each planned entry deleted, its line."""
    planned = plan_age_rule(rule, disk.entries(rule.root, now - rule.max_age_days * DAY), now, host)
    gone = [e for e in planned if disk.delete(rule.root, e.path)]
    return age_rule_line(rule, gone, len(planned) - len(gone))


def run_cleaner(disk: CleanableDisk, rule: CommandRule, budget: Stopwatch) -> str:
    """One cleaner, bounded by the budget left: its line, with what the volume gained while it ran."""
    before = disk.free_bytes()
    reply = disk.run(rule.argv, min(COMMAND_TIMEOUT, budget.left()))
    return command_line(rule, reply, disk.free_bytes() - before)


def run_cleaners(disk: CleanableDisk, due: Sequence[CommandRule], budget: Stopwatch) -> tuple[list[str], list[str]]:
    """The due cleaners in order until the budget runs out: their lines, and the names that ran (to stamp)."""
    lines: list[str] = []
    ran: list[str] = []
    for rule in due:
        if budget.expired():
            lines.append(f"disk {rule.name}: skipped, the pass's {DISK_CLEAN_BUDGET} s are spent")
            continue
        lines.append(run_cleaner(disk, rule, budget))
        ran.append(rule.name)
    return lines, ran


def disk_clean_lines(disk: CleanableDisk, host: Host, now: float, stamps_path: str, budget: Stopwatch) -> list[str]:
    """The step: every age rule of the host's table, then the cleaners due by their stamps (read once, written after)."""
    lines = [clean_by_age(disk, rule, now, host) for rule in age_rules(host)]
    stamps: dict[str, float] = read_record(stamps_path) or {}
    cleaner_lines, ran = run_cleaners(disk, due_commands(command_rules(host), stamps, now), budget)
    if ran:
        write_json(stamps_path, {**stamps, **{name: now for name in ran}})
    return lines + cleaner_lines


def disk_clean_upkeep_lines(open_disk: DiskFactory, runner: ProcessRunner) -> list[str]:
    """The upkeep's step at the clock's one read, unless the knob turns it off (the test harness does)."""
    if not knob_disk_clean():
        return ["disk cleanup: off ($AGENTCTL_DISK_CLEAN)"]
    return disk_clean_lines(open_disk(runner), this_host(), wall_epoch(), state_root("disk-clean.json"),
                            stopwatch(DISK_CLEAN_BUDGET))
