import json
import unittest

from optional import next_woo as sale
from tools.sale_times import Invalid


class FirstSale(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(sale.REPORT.read_bytes())
        self.cases = self.data["stores"][0]["cases"]
        self.result = sale.grade(self.data)

    def test_views(self):
        self.assertEqual(
            self.result["counts"],
            {
                "reads": 84,
                "active": 56,
                "window": 50,
                "dates": 52,
                "observed_updates": 70,
            },
        )
        for shop in self.data["stores"]:
            rows = [r for case in shop["cases"].values() for r in case["rows"]]
            self.assertEqual(len({r["api"]["sha256"] for r in rows}), 3)
            self.assertEqual(len({r["html"]["text_sha256"] for r in rows}), 3)
            for row in rows:
                self.assertEqual(row["api"]["sale_price"], row["api"]["unit"])

    def test_activation_without_further_put(self):
        schedule = self.cases["scheduled"]["rows"]
        self.assertEqual(
            [r["api"]["active"] for r in schedule], [False, False, False, True, True]
        )
        self.assertEqual(len({r["api"]["sha256"] for r in schedule[:3]}), 1)
        self.assertEqual(len({r["html"]["offer_sha256"] for r in schedule[:3]}), 1)
        self.assertIsNone(schedule[3]["put"])
        self.assertEqual(schedule[2]["admin"]["instance"], sale.uid(schedule[3]))
        schedule[3]["cart"]["values"][-1] += 1
        with self.assertRaises(Invalid):
            sale.grade(self.data)

    def test_continuation_or_reopening(self):
        watch = self.cases["ongoing"]
        for point, truth in (
            ("forward", "old"),
            ("same_again", "first"),
            ("second", "later"),
        ):
            verdict = sale.evaluate(watch, "ongoing", [point])
            self.assertEqual(verdict["both"], (truth, point))
        current = sale.evaluate(watch, "ongoing")
        self.assertEqual(current["window_gap"], ("old", "start_restored"))
        self.assertEqual(current["discount_gap"], ("first", "same_again"))
        watch["rows"][3]["html"]["offer"]["validFrom"] = None
        with self.assertRaises(Invalid):
            sale.grade(self.data)

    def test_full_and_skipped(self):
        self.assertEqual(
            self.result["opportunity"], {"none": 6, "reachable": 10, "elapsed": 8}
        )
        self.assertEqual(self.result["complete"]["discount_gap"], {"first": 16})
        gap = self.result["partial"]
        self.assertEqual(gap["discount_gap"]["later"], 6)
        self.assertEqual(gap["gap_stop"], {"silent": 6, "first": 2, "missed": 16})
        self.assertEqual(gap["recover"], {"silent": 6, "first": 10, "missed": 8})

    def test_date_and_money_do_not_prove_first(self):
        for name in ("same_second", "over_limit"):
            choice = sale.evaluate(self.cases[name], name)
            self.assertEqual(choice["offer"], ("missed", None))
        self.assertEqual(
            sale.evaluate(self.cases["over_limit"], "over_limit")["total_cross"],
            ("old", "price_only"),
        )
        self.assertEqual(
            sale.evaluate(self.cases["undated"], "undated")["changed"],
            ("later", "second"),
        )

    def test_history_cannot_reissue_expired_first(self):
        # Same low price and date in the next read. A hidden earlier sale changes the decision.
        case = self.cases["ongoing"]
        first = [case["rows"][0], case["rows"][11]]
        second = [case["rows"][0], case["rows"][-1]]
        self.assertEqual(first[-1]["name"], "same_again")
        self.assertIsNone(sale.notices(case["rows"], first, False))
        self.assertEqual(sale.notices(case["rows"], first, True), "same_again")
        self.assertIsNone(sale.notices(case["rows"], second, True))

    def test_evidence(self):
        raw = sale.REPORT.read_bytes()
        for value in (
            b"token",
            b"nonce",
            b"postcode",
            b"address",
            b"eyJ",
            b'"key"',
            b'"check"',
        ):
            self.assertFalse(value in raw, value)
        self.cases["ongoing"]["rows"][0]["cart"]["window"]["check"] = "sensitive"
        with self.assertRaises(Invalid):
            sale.grade(self.data)
