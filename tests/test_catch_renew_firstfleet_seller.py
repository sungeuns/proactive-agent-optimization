"""Joint publication, stock loss and right-to-left maxima in real WooCommerce fixtures."""

import unittest
from copy import deepcopy

from optional import catch_renew_firstfleet_seller as study
from tools import offerwatch_renew_firstfleet_public as public


class SellerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study.raw()
        cls.long = study.gap_raw()
        cls.report = study.check()

    def test_equivalent_publications(self):
        joint, singles = self.report["joint"], self.report["separate"]
        self.assertEqual((joint["commits"], singles["commits"]), (26, 260))
        self.assertEqual((joint["suffixes"], singles["suffixes"]), (3510, 3510))
        self.assertEqual(self.report["matchedPublicProducts"], 260)
        self.assertEqual((joint["publicBytes"], singles["publicBytes"]), (37061, 37295))
        self.assertEqual(self.report["orders"], 0)

    def test_real_seller_roundtrip(self):
        for run in [self.data["joint"], self.long]:
            logs = [[] for _ in range(10)]
            for step in run["steps"]:
                items = step["export"]
                page = public.groups("trial", items, 10)["0"]
                for kind in ("html", "json"):
                    self.assertEqual(public.parse(public.text(page, kind), kind), page)
                for i, item in enumerate(items):
                    logs[i].append(item["now"])
                    expected = public.signal.publish(
                        {"sku": item["sku"], "currency": "KRW", "rows": logs[i]}
                    )
                    self.assertEqual(item, expected)

    def test_rebound_and_equal_totals(self):
        steps = self.data["joint"]["steps"]
        a, b = steps[23]["export"][6], steps[24]["export"][6]
        self.assertEqual(a["ends"], [[1, 103000], [8, 102300]])
        self.assertEqual(b["ends"], [])
        self.assertEqual(
            b["recent"],
            [[1, 103000], [2, 102900], [3, 102800], [4, 102700], [25, 102600]],
        )
        for i, step in enumerate(steps, 1):
            self.assertEqual(step["export"][2]["recent"], [[i, 100000]])

    def test_shipping_and_cart_hold(self):
        replay = self.report["replay"]
        self.assertEqual((replay["pairs"], replay["eligible"]), (3250, 1116))
        self.assertEqual(
            (replay["priceAloneFalse"], replay["priceAloneMiss"]), (722, 534)
        )
        self.assertEqual(replay["priceThenCartMiss"], 534)
        self.assertEqual(replay["latestFeeAppliedToHistoryFalse"], 469)
        self.assertEqual(replay["latestFeeAppliedToHistoryMiss"], 333)
        self.assertEqual((replay["jointHit"], replay["jointFalse"]), (1116, 0))
        case = self.data["joint"]["controls"]
        self.assertEqual(
            case["stock_cart"],
            [[200], ["INBOX-2"], True, ["woocommerce_rest_product_out_of_stock"], []],
        )
        self.assertEqual(
            [d["sku"] for d in case["stock_public"]],
            [f"INBOX-{i}" for i in range(10) if i != 2],
        )
        self.assertEqual(len(case["restocked_public"]), 10)
        self.assertEqual(case["fee_cart"][-2], [[94500, 0, 5500, 100000, []]])
        self.assertEqual(case["fee_cart"][-1], [])
        self.assertEqual(case["late"][-1], [])

    def test_actual_pairs_require_a_hold(self):
        d = self.report["longGap"]
        self.assertEqual(d["firstIndistinguishableSeq"], 20)
        self.assertEqual(d["onGridWithBandsHits"], 5)
        self.assertEqual((d["offGridDecided"], d["offGridHeld"]), (10, 10))
        first = self.long["steps"][1]
        for i, item in enumerate(self.long["steps"][-1]["export"]):
            prior = first["commit"][i]
            budget = study.gap.BANDS[i // 2]
            self.assertEqual(public.signal.route(prior, item, budget), "uncertain")

    def test_public_thresholds_never_assert_an_unseen_crossing(self):
        # Every start, end and budget on or next to every public threshold.
        bands = study.gap.BANDS
        budgets = [b + delta for b in bands for delta in (0, -1, 1)]
        checks = 0
        for slot in range(10):
            log = []
            for step in self.long["steps"]:
                row = step["commit"][slot]
                log.append(row)
                levels = [
                    max((r[0] for r in log if study.total(r) > v), default=0)
                    for v in bands
                ]
                max_total = study.total(row)
                for previous in reversed(log[:-1]):
                    max_total = max(max_total, study.total(previous))
                    for budget in budgets:
                        truth = study.total(row) <= budget < max_total
                        decision = study.band_decision(previous, row, levels, budget)
                        if budget in bands or decision is not None:
                            self.assertIs(decision, truth)
                        checks += 1
        self.assertEqual(checks, 302400)

    def test_invalid_observations(self):
        for change in (
            lambda steps: steps[0]["export"][1].update(sku="INBOX-0"),
            lambda steps: steps[0]["commit"][1].__setitem__(0, True),
            lambda steps: steps[0]["prime"][0][-1].update(after=False),
            lambda steps: steps[16]["return"][4][-1].update(peak=[[8, 110000]]),
            lambda steps: steps[17]["export"][0]["ends"].pop(),
            lambda steps: steps[-1]["fresh"][1][-1].update(sku="INBOX-4"),
        ):
            data = deepcopy(self.data["joint"])
            change(data["steps"])
            with self.assertRaises(ValueError):
                study.verify_store(data, list(range(10)))

    def test_reject_unverified_cart(self):
        for field in (
            "coupon",
            "cursor",
            "price_cart",
            "fee_cart",
            "profile_cart",
            "stock_cart",
            "zone",
            "mixed",
            "late",
        ):
            data = deepcopy(self.data["joint"])
            logs, _, _ = study.verify_store(data, list(range(10)))
            data["controls"][field][-1] = data["controls"]["available"][-1]
            with self.subTest(field=field), self.assertRaises(ValueError):
                study.controls(data, logs)

    def test_no_cart_secret_in_results(self):
        for path in (study.RAW, study.LONG_RAW, study.OUT):
            body = path.read_bytes().lower()
            for name in (
                b'"04524"',
                b'"04525"',
                b"cart-token",
                b"lab3000",
                b"nonce",
                b"shipping_address",
                b"billing_address",
            ):
                self.assertNotIn(name, body)


if __name__ == "__main__":
    unittest.main()
