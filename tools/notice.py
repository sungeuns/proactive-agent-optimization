"""A trusted local host for one Handoff address gate and an optional fee edit stream."""

import re
import secrets
import threading
from dataclasses import dataclass

from tools import handoff as h

require = h.require
c = h.c
MODES = ("plain", "after", "timer", "notice")
PHASES = ("opening", "saved", "unchanged")
KIND = "offerwatch-fee-edit-1"


def ids(values):
    require(type(values) is list and 1 <= len(values) <= 10)
    require(all(type(k) is int and 1 <= k <= 2**31 - 1 for k in values))
    require(values == sorted(set(values)))
    return tuple(values)


@dataclass(frozen=True)
class Edit:
    ticket: str
    items: tuple

    @classmethod
    def new(cls, items):
        return cls(secrets.token_hex(16), ids(items))

    def packet(self, phase):
        require(phase in PHASES)
        return c.compact(
            {
                "format": KIND,
                "edit": self.ticket,
                "items": list(self.items),
                "phase": phase,
            }
        )

    @classmethod
    def read(cls, packet):
        require(type(packet) is bytes and 0 < len(packet) <= 512)
        data = h.memory.parse(packet)
        require(
            type(data) is dict and set(data) == {"format", "edit", "items", "phase"}
        )
        require(data["format"] == KIND and data["phase"] in PHASES)
        require(
            type(data["edit"]) is str and re.fullmatch("[a-f0-9]{32}", data["edit"])
        )
        return cls(data["edit"], ids(data["items"])), data["phase"]


def publish(items, announce, save):
    """Wrap one merchant operation. A failed write cannot announce a successful end."""
    edit = Edit.new(items)
    announce(edit.packet("opening"))
    changed = save()
    require(type(changed) is bool)
    announce(edit.packet("saved" if changed else "unchanged"))
    return changed


class Gate:
    """One trusted host, one shop, one ranked list, one delivery. No persistent approvals."""

    def __init__(self, watch, display, mode="notice", *, clock=c.millis, mono=h.steady):
        require(mode in MODES)
        ids(sorted(item[0] for item in watch))
        self.prefix = {}
        for i, item in enumerate(watch):
            sku = item[1]
            require(type(sku) is str and sku and sku not in self.prefix)
            self.prefix[sku] = frozenset(k[0] for k in watch[: i + 1])
        self.watched = frozenset(k[0] for k in watch)
        self.mode, self.display = mode, display
        self.clock, self.mono = clock, mono
        self.started = clock(), mono()
        self.last = self.started
        self.stop_at = None
        self.edits = {}
        self.dirty = set()
        self.selected = None
        self.stopped = self.used = self.released = False
        self.lock = threading.RLock()

    def stop(self):
        with self.lock:
            self.stopped = True
            self.display.stop()

    def _now(self):
        wall, mono = self.clock(), self.mono()
        if (
            wall < self.last[0]
            or mono < self.last[1]
            or abs((wall - self.started[0]) - (mono - self.started[1])) > 1000
        ):
            self.stop()
        self.last = wall, mono
        return wall, mono

    def receive(self, packet):
        """The host must first authenticate the merchant and isolate its channel."""
        with self.lock:
            if self.stopped or self.mode == "plain":
                return
            try:
                edit, phase = Edit.read(packet)
                if self.mode != "notice" and phase == "opening":
                    return
                if not self.watched.intersection(edit.items):
                    return
                prev = self.edits.get(edit.ticket)
                if prev:
                    require(prev[0] == edit.items)
                    if phase == prev[1] or phase == "opening":
                        return
                    require(prev[1] == "opening")
                require(prev or len(self.edits) < 32)
                self.edits[edit.ticket] = edit.items, phase
                if self.released and phase != "unchanged":
                    self.dirty.update(edit.items)
                    if self.selected and self.dirty.intersection(
                        self.prefix[self.selected]
                    ):
                        self.stop()
            except (ValueError, TypeError, IndexError, KeyError, RecursionError):
                self.stop()

    def ready(self, ready_at, until):
        """Poll at wait-ready. True releases the address once, None means wait, False declines."""
        with self.lock:
            require(
                type(ready_at) is int
                and type(until) is int
                and 0 < until - ready_at <= 15000
            )
            require(not self.released)
            wall, mono = self._now()
            if self.stop_at is None:
                self.stop_at = (ready_at, until, mono + until - wall)
            require(self.stop_at[:2] == (ready_at, until))
            if self.stopped or wall >= until or mono >= self.stop_at[2]:
                self.stop()
                return False
            if wall < ready_at + (600 if self.mode == "timer" else 0):
                return None
            if any(phase == "opening" for _, phase in self.edits.values()):
                return None
            self.released = True
            return True

    def confirm(self):
        with self.lock:
            now, steady = self._now()
            return (
                self.released
                and not self.stopped
                and not self.used
                and (now < self.stop_at[1] and steady < self.stop_at[2])
            )

    def deliver(self, result):
        """Call only on successful child exit. Never pass a merchant message here."""
        with self.lock:
            if not self.confirm():
                return False
            self.used = True
            if result.get("state") != "checked" or len(result.get("alerts", [])) != 1:
                return False
            alert = result["alerts"][0]
            key = alert["sku"]
            if key not in self.prefix or self.dirty.intersection(self.prefix[key]):
                return False
            wall, mono = self._now()
            if (
                self.stopped
                or wall >= self.stop_at[1]
                or mono >= self.stop_at[2]
                or not alert["checked"] <= wall <= alert["show_by"]
            ):
                return False
            self.selected = key
            return self.display.deliver(result)

    def poll(self):
        with self.lock:
            self._now()
            self.display.poll()
