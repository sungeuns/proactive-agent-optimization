"""Require the original typed receipt and allow independent scheduled checks."""

import json

from tools.beacon_review import Review as Base
from tools.sale_times import require

AUDITS = (0, 3, 6)


def freeze(result):
    if type(result) is not dict:
        return None
    try:
        if (
            type(result["spent"]) is not int
            or result["spent"] != 1
            or type(result["reads"]) is not int
            or result["reads"] != 2
            or result["subcodes"] != [200, 201]
            or not all(type(n) is int for n in result["subcodes"])
        ):
            return None
        return json.dumps(
            result, allow_nan=False, sort_keys=True, separators=(",", ":")
        )
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return None


class Review(Base):
    """Use with a single serialized local worker and a new grant for each watch."""

    def __init__(self, policy, mode, *, audit=False, gate=None):
        require(type(audit) is bool and (not audit or mode == "combined"))
        super().__init__(policy, mode, gate=gate)
        self._fixed = audit
        self._receipt = None

    def _same(self, result):
        return self._receipt is not None and self._receipt == freeze(result)

    def recheck(self, result, tag, terms):
        if not self.turns:
            self._receipt = freeze(result)
        if not self._same(result):
            self.cancel("receipt")
            return False
        if self._fixed and self.turns in AUDITS:
            # Every valid counter response differs from None. Save its value only
            # after the independent condition read has also succeeded.
            self.reference = None
        ok = super().recheck(result, tag, terms)
        if ok and not self._same(result):
            self.cancel("receipt")
            return False
        return ok

    def show(self, result, send, close):
        if not self._same(result):
            if self.turns:
                self.cancel("receipt")
            return False
        return super().show(result, send, close)
