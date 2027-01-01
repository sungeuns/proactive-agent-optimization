"""Independent price, identity, consent and timing controls for the local lab."""

import unittest
from copy import deepcopy

from optional.lantern_latch_pulse_gap_window_overlap_shop_gate import check

OBSERVED = 1_700_000_000
START = OBSERVED * 1000
NOW = START + 2000
TICKET = {
    "status": "review",
    "sent": False,
    "may_display": False,
    "scheduled": False,
    "total": 99000,
    "observed": OBSERVED,
    "over_at": OBSERVED - 60,
}
CART = {
    "sku": "SKU0000",
    "quantity": 1,
    "currency": "KRW",
    "stock": True,
    "unit": 95000,
    "fee": 4000,
    "total": 99000,
    "at": NOW - 300,
    "end": NOW - 100,
    "until": START + 12000,
}
INPUT = {
    "ticket": TICKET,
    "quote": CART,
    "sku": "SKU0000",
    "cap": 100000,
    "observed": OBSERVED,
    "sale": START + 12000,
    "firm": NOW + 5000,
    "now": NOW,
    "consent": True,
}


class Gate(unittest.TestCase):
    def verify(self, expected, **changes):
        with self.subTest(expected=expected, changes=changes):
            self.assertEqual(check(**(INPUT | changes)), expected)

    def test_ready_exact_limit_free_shipping_and_no_state(self):
        args = deepcopy(INPUT)
        for _ in range(2):
            self.assertEqual(check(**args), "ready")
        self.assertEqual(args, INPUT)
        self.verify("ready", cap=99000, quote=CART | {"unit": 99000, "fee": 0})
        self.verify("ready", now=START, quote=CART | {"at": START, "end": START})

    def test_precedence(self):
        self.verify("empty", ticket=None, consent=False, quote=None, now=None)
        for consent in (False, 1, "yes", None):
            self.verify("withdrawn", consent=consent, ticket={}, quote={}, now=None)
        self.verify("invalid", ticket={}, quote={}, firm=NOW)
        self.verify("cart", quote=CART | {"at": START, "stock": False}, firm=NOW)
        self.verify("stale", quote=CART | {"at": START}, firm=NOW)

    def test_shape_and_strict_numbers(self):
        for param, base, reason in (
            ("ticket", TICKET, "invalid"),
            ("quote", CART, "cart"),
        ):
            for malformed in (False, [], "data", base | {"extra": False}):
                self.verify(reason, **{param: malformed})
            for key, value in base.items():
                partial = base.copy()
                del partial[key]
                self.verify(reason, **{param: partial})
                for mutation in (None, [], {}, str(value).lower()):
                    if mutation != value:
                        self.verify(reason, **{param: base | {key: mutation}})
                if isinstance(value, int):
                    for mutation in (
                        float(value),
                        int(value) if type(value) is bool else True,
                    ):
                        self.verify(reason, **{param: base | {key: mutation}})
        for key in ("observed", "sale", "firm", "now", "cap"):
            for value in (0, -1, 10**15, False, True, float(INPUT[key]), None):
                self.verify("invalid", **{key: value})
        for sku in ("", "a/b", "a\n", "A" * 51, 123):
            self.verify("invalid", sku=sku, quote=CART | {"sku": sku})

    def test_ticket_identity_and_age(self):
        for changes in (
            {"status": "ready"},
            {"total": 0},
            {"total": 100001},
            {"observed": OBSERVED - 1},
            {"over_at": 0},
            {"over_at": OBSERVED},
            {"over_at": OBSERVED + 1},
            {"sent": True},
            {"scheduled": True},
            {"may_display": True},
        ):
            self.verify("invalid", ticket=TICKET | changes)
        self.verify("invalid", now=START - 1)
        self.verify("invalid", cap=98999)
        ticket = TICKET | {"over_at": OBSERVED + 2 - 10800}
        self.verify("ready", ticket=ticket)
        self.verify("invalid", ticket=ticket, now=NOW + 1)

    def test_cart_substitution_and_interval(self):
        for fields in (
            {"sku": "SKU0001"},
            {"currency": "USD"},
            {"quantity": 2},
            {"stock": False},
            {"total": 98000, "unit": 94000},
            {"total": 100000, "fee": 5000},
            {"fee": -1, "unit": 99001},
            {"fee": 99000, "unit": 0},
            {"fee": 5000},
            {"until": CART["until"] - 1},
            {"at": START - 1},
            {"at": NOW},
            {"end": NOW + 1},
        ):
            self.verify("cart", quote=CART | fields)
        self.verify("cart", quote=None)
        for age, status in ((1599, "ready"), (1600, "stale"), (1601, "stale")):
            self.verify(status, quote=CART | {"at": NOW - age, "end": NOW})

    def test_each_deadline_independently(self):
        for lead in (-1, 0, 3629, 3630, 3631):
            expected = "ready" if lead == 3631 else "late"
            self.verify(expected, firm=NOW + lead)
            self.verify(expected, sale=NOW + lead, quote=CART | {"until": NOW + lead})
