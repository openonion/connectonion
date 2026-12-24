"""Track the time a single daemon request spends preparing WTF Browser."""

import time
from contextlib import contextmanager
from contextvars import ContextVar

ALLOWANCE = 15 * 60
LAUNCH_VERBS = {"open_browser", "go_to", "newtab"}


class Preparation:
    def __init__(self):
        self.started = None
        self.spent = 0.0

    def elapsed(self):
        active = time.monotonic() - self.started if self.started is not None else 0
        return min(ALLOWANCE, self.spent + active)


current = ContextVar("browser_preparation", default=None)


@contextmanager
def measure(mode):
    clock = current.get()
    if mode == "system" or clock is None:
        yield
        return
    clock.started = time.monotonic()
    try:
        yield
    finally:
        clock.spent = clock.elapsed()
        clock.started = None
