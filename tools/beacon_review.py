"""Host experiment. Recheck the original cart's exact conditions on an edit or gap."""

from copy import deepcopy
from http.client import HTTPException

from tools.beacon import Receipt, parse
from tools.sale_times import require

MODES = ("push", "both", "direct", "select", "combined")
TAGGED = ("both", "select", "combined")


def matches(receipt, body):
    try:
        proof = receipt["proof"]
        expected = {
            "unit": proof["unit"],
            "shipping": receipt["values"][1],
            "stock": True,
            "sale": True,
            "start": proof["start"],
            "end": proof["end"],
        }
        return (
            type(body) is dict
            and body.keys() == expected.keys()
            and all(
                type(body[k]) is type(value) and body[k] == value
                for k, value in expected.items()
            )
        )
    except (TypeError, IndexError, KeyError):
        return False


class Review(Receipt):
    """One local receipt. A valid public read can keep an existing display only."""

    def __init__(self, policy, mode, *, gate=None):
        require(mode in MODES[2:])
        super().__init__(policy, "both", gate=gate)
        self.direct = mode == "direct"
        self.probes = 0
        self.turns = 0
        self._original = None

    def check(self, result, sample):
        raise ValueError("Use recheck with the authorized source callbacks")

    def start(self, baseline=None):
        if self.direct:
            require(self.mark is None and baseline is None)
            self.mark = self.gate.start()
        else:
            super().start(baseline)

    def recheck(self, result, tag, terms):
        if self.reason:
            return False
        require(self.mark is not None)
        if not self.turns:
            self._original = deepcopy(result)
        elif self._compared is not result or self._original != result:
            self.cancel("receipt")
            return False
        self.turns += 1
        if self.turns > 8:
            self.cancel("limit")
            return False
        current = None
        if not self.direct:
            try:
                current = parse("both", tag())
            except (ValueError, OSError, RecursionError, HTTPException):
                self.direct = True
        if self.reason:
            return False
        if self.direct or current != self.reference:
            self.probes += 1
            try:
                ok = matches(result, terms())
            except (ValueError, OSError, RecursionError, HTTPException):
                ok = False
            if not ok:
                self.cancel("terms")
                return False
            if not self.direct:
                self.reference = current
        self._compared = result
        return self.reason is None

    def show(self, result, send, close):
        if not self.turns or self._original != result:
            return False
        return super().show(result, send, close)
