"""Native totals, exact membership and paired read order checks."""

import unittest

from optional import catch_renew_firstbasket_native as study


class NativeBasket(unittest.TestCase):
    def test_boundary(self):
        data = study.check()
        steps = data["scenarios"]
        self.assertEqual(steps["edge"]["cart"], 110000)
        self.assertEqual(steps["below"]["cart"], 114999)
        self.assertEqual(steps["couponEdge"]["couponCart"], 110000)
        self.assertEqual(steps["couponBelow"]["couponCart"], 114999)
        self.assertEqual(data["afterExpiry"], 360000)
        self.assertEqual(data["groups"]["10"]["excess"], 50000)

    def reject(self, damage):
        for zone in (0, 1):
            data = study.frozen()
            damage(data["stores"][zone])
            with self.assertRaises(ValueError):
                study.summarize(data)

    def test_wrong_same_total(self):
        def swap(store):
            store["wrong"][5][2][0] = 2

        self.reject(swap)

    def test_quantity(self):
        def extra(store):
            store["double"][5][0][1] = 1

        self.reject(extra)

    def test_discount(self):
        def fake(store):
            store["scenarios"]["couponBelow"]["coupon"][6][2] = 0

        self.reject(fake)

    def test_expiry(self):
        def before(store):
            store["scenarios"]["short"]["term"]["until"] = store["late"]["page"][0]

        self.reject(before)

    def test_out(self):
        def removed(store):
            store["scenarios"]["out"]["again"][6][4] = []

        self.reject(removed)

    def test_stock_hidden(self):
        def invalid(store):
            store["scenarios"]["out"]["hidden"][8][0][0] = 0

        self.reject(invalid)

    def test_selection(self):
        def wrong(store):
            store["groups"][0]["included"][-1][0][2] = False

        self.reject(wrong)

    def test_profile(self):
        def wrong(store):
            store["groups"][0]["fullCart"][7] = "pickup"

        self.reject(wrong)

    def test_coupon_redistributed(self):
        def extra(store):
            store["coupon"][5][0][3] += 1

        self.reject(extra)

    def test_identity(self):
        def count(store):
            store["singles"][0][1][5][0][1] = True

        self.reject(count)


class ReadOrder(unittest.TestCase):
    def test_pairs(self):
        summary = study.check()["timing"]
        self.assertEqual(summary["edits"], 36)
        self.assertEqual(summary["sameSecond"], 36)
        self.assertEqual(
            {k: v["wrong"] for k, v in summary["paired"].items()},
            {"PC": 6, "CP": 8, "PCP": 2, "CPC": 0},
        )
        for k in ("PCP", "CPC"):
            self.assertEqual(summary["sequences"][k]["wrongAfter3"], 6)
            self.assertEqual(summary["sequences"][k]["expired"], 0)

    def reject(self, damage):
        data = study.audit.frozen()
        change = data["stores"][0]["trials"][1]
        self.assertEqual(change["kind"], "threshold")
        damage(change)
        with self.assertRaises(ValueError):
            study.audit.summarize(data, study)

    def test_last_step(self):
        def wrong(change):
            change["witness"][1][-1][6][3] = 110000

        self.reject(wrong)

    def test_order(self):
        def backward(change):
            change["reads"][1][1] = change["reads"][0][1]

        self.reject(backward)

    def test_price(self):
        def wrong(change):
            change["reads"][2][-1][-1][2][1] += 1

        self.reject(wrong)

    def test_commit(self):
        def skip(change):
            change["change"][2][1] = 110000

        self.reject(skip)

    def test_witness(self):
        def wrong(change):
            change["witness"][1][-1][0] = 0

        self.reject(wrong)
