"""Experimental acknowledgement of the current edit counters in a disposable shop."""

import json
import re

from tools import swift_display
from tools.sale_times import require, unique

MODES = ("push", "html", "product", "text", "both")
REVISIONS = MODES[2:]
PATHS = {m: "/trial/11/" + m for m in REVISIONS}
PATTERN = re.compile(r"<p>상품 변경 ([0-9]{1,19})회 · 배송 변경 ([0-9]{1,19})회</p>")


def parse(mode, raw):
    require(mode in REVISIONS and type(raw) is bytes and 0 < len(raw) <= 128)
    if mode == "text":
        m = PATTERN.fullmatch(raw.decode())
        require(m is not None)
        values = dict(zip(("product", "shipping"), map(int, m.groups()), strict=True))
    else:
        values = json.loads(raw.decode(), object_pairs_hook=unique)
    require(
        type(values) is dict
        and set(values)
        == ({"product"} if mode == "product" else {"product", "shipping"})
    )
    require(all(type(n) is int and 0 <= n < 2**63 for n in values.values()))
    return values


class Receipt:
    """Scope one in-memory gate to a grant. A failed comparison can only suppress it."""

    def __init__(self, policy, mode, *, gate=None):
        require(mode in MODES)
        self.mode = mode
        self.gate = gate or swift_display.Gate(policy)
        self.mark = None
        self.reference = None
        self._compared = None
        self.reason = None

    def cancel(self, reason):
        if self.reason is None:
            self.reason = reason
        self.gate.invalidate()

    def start(self, baseline=None):
        require(self.mark is None)
        if self.mode in REVISIONS:
            self.reference = parse(self.mode, baseline)
        else:
            require(baseline is None)
        self.mark = self.gate.start()

    def check(self, result, sample):
        """Input comes from the host's configured same-store connection only."""
        if self.reason:
            return False
        require(self.mark is not None and self.mode != "push")
        if sample is None:
            self.cancel("unavailable")
        elif self.mode == "html":
            if not (
                type(sample) is dict
                and set(sample) == {"unit", "sale", "check_at"}
                and sample["sale"] is True
                and sample["check_at"] is None
                and type(sample["unit"]) is int
                and type(result) is dict
                and type(result.get("proof")) is dict
                and sample["unit"] == result["proof"].get("unit")
            ):
                self.cancel("price")
        else:
            try:
                current = parse(self.mode, sample)
            except (ValueError, UnicodeError, RecursionError):
                self.cancel("unavailable")
            else:
                if current != self.reference:
                    self.cancel("revision")
        if self.reason is None:
            self._compared = result
        return self.reason is None

    def show(self, result, send, close):
        if self.mode != "push" and (result is None or result is not self._compared):
            return False
        return self.gate.show(self.mark, result, send, close)
