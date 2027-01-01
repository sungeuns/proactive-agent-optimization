"""Single-scope, in-memory public guest-price pilot. Only the merchant calls the cart."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Release:
    # The host approves this one scope, not a customer cart, session or address.
    scope: tuple
    unit: int
    until: int
    marker: str

    def __post_init__(self):
        if (
            self.scope != ("lab", "OW-A", "KR", "63122", "KRW", "guest", 1)
            or type(self.scope[-1]) is not int
            or type(self.unit) is not int
            or not 1 <= self.unit <= 10**9
            or type(self.until) is not int
            or self.until <= 0
            or not isinstance(self.marker, str)
            or not re.fullmatch("[0-9a-f]{24}", self.marker)
        ):
            raise ValueError("unrecognized public guest scope")


def amount(unit, quote):
    if type(quote) is not dict or set(quote) != {
        "status",
        "unit",
        "shipping",
        "fee",
        "total",
    }:
        raise ValueError("unknown or personal response")
    if (
        any(type(x) is not int or not 0 <= x <= 10**9 for x in quote.values())
        or quote["status"] != 201
        or quote["unit"] != unit
        or quote["total"] != unit + quote["shipping"] + quote["fee"]
    ):
        raise ValueError("inconsistent public amount")
    return quote["total"]


class Merchant:
    """Use in one serialized, explicitly public, single-store event only.

    Every cohort must get an authoritative opening release. Customers never
    submit a cart. Keep one aggregate amount; withhold it on inconsistent data.
    """

    def __init__(self):
        self.clear()

    def clear(self):
        self.last = None
        self.total = None

    def bulletin(self, opened, cart, refresh, clock):
        previous, stored = self.last, self.total
        self.clear()
        if type(opened) is not Release or not self.in_time(opened, clock):
            return None
        total = stored if previous == opened else amount(opened.unit, cart())
        current = refresh()
        if (
            type(current) is not Release
            or current.scope != opened.scope
            or current.until != opened.until
            or current.unit != opened.unit
            or not self.in_time(current, clock)
        ):
            return None
        if opened != current:
            total = amount(current.unit, cart())
            confirmed = refresh()
            if type(confirmed) is not Release or confirmed != current:
                return None
        if not self.in_time(current, clock):
            return None
        self.last = current
        self.total = total
        return current, total

    @staticmethod
    def in_time(release, clock):
        t = clock()
        return type(t) is int and 0 < t < release.until - 1400


def decide(release, total, now, cap, *, allowed, seen):
    if allowed is not True or seen is not False:
        return "withdrawn"
    if (
        type(release) is not Release
        or type(total) is not int
        or type(cap) is not int
        or not release.unit <= total <= 10**9
        or not 0 <= cap <= 10**9
    ):
        return "reject"
    if type(now) is not int or not 0 < now < release.until - 1400:
        return "late"
    return "candidate" if total <= cap else "over"
