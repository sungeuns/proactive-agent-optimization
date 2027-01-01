"""One-shot local display gate for a trusted Swift worker and one watched SKU."""

import threading
import time
from copy import deepcopy

from tools import agenda as a
from tools.lead_reader import require


def steady():
    return time.monotonic_ns() // 1_000_000


class Gate:
    """Signal any relevant change, withdrawal or known event gap via invalidate().

    The local host owns the grant, serializes notices per watch and polls independently.
    A missing signal cannot be inferred from a successful cart response.
    """

    def __init__(self, policy, *, clock=a.c.millis, mono=steady):
        self._clock, self._mono = clock, mono
        self._policy = deepcopy(policy)
        a.rules(self._policy, clock())
        require(policy["budget"] == 1 and policy["reads"] == 2)
        self._lock = threading.Lock()
        self._marker = None
        self._started = None
        self._retired = False
        self._used = False
        self._current = None

    def start(self):
        """Start once immediately before the second tick, after the initial cue."""
        with self._lock:
            require(self._marker is None and not self._retired)
            self._marker = object()
            self._started = self._clock()
            return self._marker

    def invalidate(self):
        """Revoke before display or ask the host to close an already visible receipt."""
        with self._lock:
            self._retired = True
            current, self._current = self._current, None
        if current:
            close, handle, _, _ = current
            close(handle)

    def poll(self):
        with self._lock:
            current = self._current
        if current and (self._clock() >= current[2] or self._mono() >= current[3]):
            self.invalidate()

    def _receipt(self, result):
        p = self._policy
        require(result["state"] == "checked" and result["subcodes"] == [200, 201])
        require(result["reads"] == 2 and result["spent"] == 1 and not result["hide"])
        (alert,) = result["alerts"]
        stamp, proof = result["checked"], result["proof"]
        require(self._started <= result["at"] <= result["private"][-1][0] <= stamp)
        a.valid(proof, p, result["private"][-1][0], stamp)
        unit, shipping, discount, total = result["values"]
        require(all(type(x) is int for x in result["values"]))
        require(unit == proof["unit"] == result["page"]["unit"])
        require(discount == 0 and shipping == p["shipping"])
        require(unit + shipping == total <= p["item"][2])
        expires = min(
            p["until"] * 1000,
            proof["end"] * 1000 - a.n.SKEW,
            proof["read"] * 1000 + a.n.AGE,
        )
        end = min(stamp + a.n.k.DISPLAY, expires - a.n.k.GUARD)
        require(stamp + a.MINIMUM <= expires)
        require(
            alert
            == {
                "number": 1,
                "sku": p["item"][1],
                "total": total,
                "checked": stamp,
                "expires": expires,
                "hide_by": end,
            }
        )
        now = self._clock()
        require(stamp <= now and now + 3000 <= end)
        return {
            "basis": "cart_response",
            "sku": p["item"][1],
            "total": total,
            "as_of_s": proof["read"],
            "hide_by": end,
            "timeout_ms": end - now,
        }

    def show(self, marker, result, send, close):
        """Use only the full local tick result. A remote packet cannot initiate display."""
        with self._lock:
            if (
                self._retired
                or self._used
                or marker is None
                or marker is not self._marker
            ):
                return False
            self._used = True
            try:
                payload = self._receipt(result)
            except (ValueError, KeyError, TypeError, IndexError):
                return False
            until = payload["hide_by"]
            limit = self._mono() + payload["timeout_ms"]
        # A host callback can synchronously revoke a watch. Never hold the lock across it.
        handle = send(payload)
        require(type(handle) is int and handle > 0)
        with self._lock:
            if not self._retired and self._clock() < until and self._mono() < limit:
                self._current = close, handle, until, limit
                return True
        close(handle)
        return False
