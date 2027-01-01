"""Offline reversal, scope, timing and store response tests."""

import unittest

from optional import catch_renew_honour_woo as lab


class HonourStore(unittest.TestCase):
    def test_totals(self):
        stats = lab.verified()
        self.assertEqual((stats["calls"], stats["carts"]), (396, 116))
        rows = stats["rows"]
        self.assertEqual([rows[k]["exact_rises"] for k in lab.ARMS], [0, 2, 6, 6])
        self.assertEqual([rows[k]["inside_budget"] for k in lab.ARMS], [0, 6, 6, 6])
        self.assertEqual(
            [rows[k]["support_rises"] for k in lab.ARMS], [0, 6000, 2702, 2702]
        )
        self.assertEqual([rows[k]["wrong_scope"] for k in lab.ARMS], [0, 10, 10, 0])
        self.assertEqual([rows[k]["expiry_discount"] for k in lab.ARMS], [0, 2, 2, 0])
        self.assertEqual(sum(r["blocked"] for r in rows.values()), 8)
        self.assertEqual(sum(r["late_discount"] for r in rows.values()), 0)
        self.assertEqual(sorted(stats["expiry_ms"]), [302, 311, 337, 351])

    def tamper(self, name, arm, action):
        d = lab.read()
        case = next(c for c in d[1]["cases"] if c["name"] == name)
        row = next(r for r in case["rows"] if r["arm"] == arm)
        action(row)
        with self.assertRaises(ValueError):
            lab.audit(d)

    def test_amount_and_scope(self):
        self.tamper("one", "cap", lambda r: r["bill"].update(total=100001))
        self.tamper("some", "adjust", lambda r: r["coupon"].update(amount=1))
        self.tamper("fee", "cap", lambda r: r.update(fee=True))
        self.tamper("zone", "fixed", lambda r: r.update(zone="04524"))
        self.tamper("stock", "cap", lambda r: r.update(status=201))
        self.tamper("qty", "adjust", lambda r: r.update(qty=1))

    def test_boundary_and_trace(self):
        self.tamper("edge", "fixed", lambda r: r.update(started=r["started"] - 1000))
        self.tamper("late", "adjust", lambda r: r["coupon"].update(status=200))
        self.tamper("one", "cap", lambda r: r["checks"][0].__setitem__(1, False))
        self.tamper(
            "full", "cap", lambda r: r["checks"][0].__setitem__(0, r["started"])
        )
        self.tamper("zone", "fixed", lambda r: r["events"].pop())
        self.tamper(
            "full", "base", lambda r: r["events"][1].__setitem__(2, r["finished"] + 1)
        )

    def test_installation_and_ordinals(self):
        for change in (
            lambda d: d[1]["end"].__setitem__(1, 1),
            lambda d: d[0]["cases"].reverse(),
            lambda d: d[0]["cases"][3]["rows"].pop(),
            lambda d: d[1]["terms"].update(end=d[1]["terms"]["end"] + 1000),
        ):
            d = lab.read()
            change(d)
            with self.assertRaises(ValueError):
                lab.audit(d)

    def test_fall(self):
        d = lab.read()
        for run in d:
            data = next(c for c in run["cases"] if c["name"] == "lower")
            totals = {r["arm"]: r["bill"]["total"] for r in data["rows"]}
            self.assertEqual(
                totals, {"cap": 99500, "adjust": 99500, "fixed": 98500, "base": 99500}
            )
