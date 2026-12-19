import logging
import time

STALL_LIMIT = 150
RELAUNCH_REST = 1800
WAKE_WINDOW = 600


class Recovery:
    def __init__(self, restart, carry, recovered=False):
        self.restart = restart
        self.carry = carry
        self.relaunch_after = time.monotonic() + RELAUNCH_REST if recovered else 0.0
        self.woke_at = None
        self.busy = None

    def began(self, what):
        self.busy = (what, time.monotonic())

    def rested(self):
        self.busy = None

    def healthy(self):
        self.relaunch_after = 0.0

    def woke(self):
        self.woke_at = time.monotonic()
        self.relaunch_after = 0.0

    def give_up_after(self):
        fresh = self.woke_at is not None and time.monotonic() - self.woke_at < WAKE_WINDOW
        return 2 if fresh else 4

    def relaunch(self, reason):
        if self.restart is None or time.monotonic() < self.relaunch_after:
            return False
        logging.warning("%s, restarting the app for a clean Bluetooth session", reason)
        self.relaunch_after = float("inf")
        self.restart(self.carry().arguments())
        return True

    def stalled(self):
        busy = self.busy
        if busy is None:
            return None
        spent = time.monotonic() - busy[1]
        return (busy[0], spent) if spent > STALL_LIMIT else None

    def unstick(self, what, spent):
        if spent > STALL_LIMIT * 6:
            self.relaunch_after = 0.0
        return self.relaunch(f"{what} has been running for {spent:.0f} s")
