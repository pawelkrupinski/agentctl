# agentctl, part `checkslot`: a check slot: its lease (Slot, check_slot), a check's record, and the slot cap adjusted to the machine's memory pressure
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

from agentctl.govpool import WIDTH_ENV
from agentctl.clock import epoch_now
from agentctl.govknobs import knob_gov_admit_max
from agentctl.core import print_error
from agentctl.govbudget import GOV_MEM_GB, checks_cap, checks_dir, slot_holders
from agentctl.govusage import GOV_JOB_CORES
from agentctl.gov import gov_admit
import contextlib
import json
import os
import time
from agentctl.checkcap import maybe_adjust_cap
from agentctl.ports import InboxSink


class Slot:
    def __init__(self, label, cls="check", *, machine):
        self.machine = machine
        self.label, self.cls, self.ticket, self.waited, self.t0 = label, cls, None, 0.0, None
        self.samples, self.running, self.cap, self._last_sample = [], 0, 0, 0.0
        self.rc, self.out = None, ""  # the check's result: set by done(); None while it runs

    def sample(self, force=False):
        if force or time.monotonic() - self._last_sample >= 30:  # wall: waits on and times real processes and threads
            self._last_sample = time.monotonic()  # wall: waits on and times real processes and threads
            try:
                self.samples.append(self.machine.sample())
            except (OSError, ValueError) as e:  # a reading the machine would not give: the check goes on without it
                print_error(f"could not sample the machine for a check: {e}")

    def done(self, rc, out):
        self.rc, self.out = rc, out

    def env(self, env):
        """The hook's environment: its sbt JVM is admitted at this check's priority, and its sbt-warm calls take no cores
        ticket of their own (KINOWO_GOV_CPU_HELD): this check's ticket is charged the hook's cores already. So is every
        parallel runner in it: THE GOVERNED FAN-OUT (govpool.py, movies' scripts/gov-parallel) takes no ticket under
        $AGENTCTL_GOV_WIDTH and runs at most the cores this ticket is charged."""
        cores = int(float((self.ticket.rec if self.ticket else {}).get("cores") or GOV_JOB_CORES["check"]))
        return dict(env, KINOWO_GOV_CLASS=self.cls, KINOWO_GOV_CPU_HELD="1", **{WIDTH_ENV: str(max(1, cores))})


@contextlib.contextmanager
def check_slot(repo, label, cls="check", *, machine, inbox: InboxSink):
    """Hold a check ticket of the governor for a pre-commit check run (waiting, with a line saying why, until it is
    admitted). Records the run in runs.jsonl and adjusts the cap afterwards."""
    slot = Slot(label, cls, machine=machine)
    slot.ticket = gov_admit(cls, GOV_MEM_GB["check"], label, kind="check",
                            max_wait=knob_gov_admit_max(), machine=machine)
    slot.waited, slot.cap = slot.ticket.waited, checks_cap(machine.ram_gb())
    slot.running = len(slot_holders())
    slot.t0, slot.rc = time.monotonic(), None  # wall: waits on and times real processes and threads
    slot.sample(force=True)
    try:
        yield slot
    finally:
        slot.sample(force=True)
        record_check(slot, time.monotonic() - slot.t0)  # wall: waits on and times real processes and threads
        slot.ticket.release()
        try:
            maybe_adjust_cap(machine.ram_gb(), epoch_now(), inbox=inbox)
        except (OSError, ValueError, KeyError) as e:  # the cap's files unreadable: kept as it was
            print_error(f"could not adjust the check cap: {e}")


def record_check(slot, duration):
    def mx(i):
        vals = [x[i] for x in slot.samples if x and x[i] is not None]
        return max(vals) if vals else None
    rec = {"at": epoch_now(), "label": slot.label, "duration": round(duration, 1), "waited": round(slot.waited, 1),
           "cap": slot.cap, "running": slot.running, "rc": slot.rc, "load1": mx(0), "cpu": mx(1), "pressure": mx(2),
           "swap_mb": mx(3), "swap_mb_start": slot.samples[0][3] if slot.samples and slot.samples[0] else None}
    with open(os.path.join(checks_dir(), "runs.jsonl"), "a") as f:
        f.write(json.dumps(rec) + "\n")


