"""Display-owner helper. One instance per live grant. Call poll independently of network I/O."""

import threading
import time

from tools.cutoff import GUARD, c, require


def steady():
    return time.monotonic_ns() // 1000000


class Owner:
    def __init__(self, send, close, *, clock=c.millis, mono=steady):
        self.send = send
        self.close = close
        self.clock = clock
        self.mono = mono
        self.lock = threading.Lock()
        self.seen = 0
        self.current = None
        self.stopped = False

    def _close(self):
        if self.current:
            _, handle, _, _ = self.current
            self.close(handle)
            self.current = None

    def poll(self):
        with self.lock:
            if self.current and (
                self.clock() >= self.current[2] or self.mono() >= self.current[3]
            ):
                self._close()

    def deliver(self, decision):
        """Consume the ordered local agent output only. Never pass in a seller packet."""
        with self.lock:
            if self.stopped:
                return False
            for number in decision["hide"]:
                self.seen = max(number, self.seen)
                if self.current and self.current[0] == number:
                    self._close()
            if not decision["alerts"]:
                return False
            (alert,) = decision["alerts"]
            num = alert["number"]
            if num <= self.seen:
                return False
            self.seen = num
            self._close()
            now = self.clock()
            if not (alert["checked"] <= now and now + 3000 + GUARD <= alert["expires"]):
                return False
            end = min(alert["hide_by"], alert["expires"] - GUARD)
            if end - now < 3000:
                return False
            duration = end - now
            at = self.mono() + duration
            handle = self.send(alert, duration)
            require(handle is not None)
            self.current = num, handle, end, at
            if self.clock() >= end or self.mono() >= at:
                self._close()
                return False
            return True

    def stop(self):
        with self.lock:
            self.stopped = True
            self._close()
