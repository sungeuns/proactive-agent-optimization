"""Validate the independent Woo Store API snapshots without booting a server."""

import unittest

from optional import catch_renew_offercheck_woo as lab


class OfferCheckWoo(unittest.TestCase):
    def test_scope_orders_and_restarts(self):
        data = lab.frozen()
        report = lab.analyze(data)
        self.assertEqual((report["carts"], report["adds"]), (192, 416))
        self.assertEqual(report["hidden"], [12, 13, 15])
        for shop in data["shops"]:
            rows = shop["rows"]
            self.assertEqual(rows[1], rows[2])
            self.assertEqual(rows[0], rows[3])
            self.assertEqual(rows[4], rows[11])
            for row in rows:
                amounts = [c["total"] for c in row["carts"]]
                self.assertEqual(amounts[:3], [amounts[0]] * 3)
                a, b = row["units"]
                self.assertEqual(amounts[3:], [a + b, 3 * a + b, amounts[0] + b])

    def test_one_won_different(self):
        rows = lab.frozen()["shops"][0]["rows"]
        c = rows[4]["carts"][0]
        self.assertEqual(c["lines"][0], [2, 90001, 180001])
        self.assertEqual(c["raw"][0], [6, 90000500000])
        self.assertEqual(lab.precise(c), 277001)
        self.assertEqual(rows[10]["carts"][0]["total"], 277002)
        self.assertEqual(lab.display_total(rows[10]), 277001)
        c["raw"][0][1] += 1
        with self.assertRaises(ValueError):
            lab.precise(c)

    def test_negative_controls_and_stale_copy(self):
        data = lab.frozen()
        rows = data["shops"][0]["rows"]
        self.assertEqual(rows[10]["text"], rows[12]["text"])
        self.assertEqual(rows[12]["carts"][0]["total"], 289000)
        self.assertIsNone(rows[13]["text"])
        self.assertEqual(lab.display_total(rows[13]), 289000)
        self.assertEqual(rows[13]["carts"][0]["total"], 277001)
        for text in ("", "2개 합계 200,001원", "2개 합계 96,000원", "2개 합계 18,00원"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                lab.display_total(rows[13] | {"text": text})

    def test_tampering(self):
        for field in ("total", "lines", "steps", "raw"):
            data = lab.frozen()
            row = data["shops"][1]["rows"][1]["carts"][5]
            row[field] = 0
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.analyze(data)
        data = lab.frozen()
        data["shops"][0]["rows"][0]["carts"][1]["lines"][1][0] = True
        with self.assertRaises(ValueError):
            lab.analyze(data)

    def test_reentries_and_costs(self):
        report = lab.analyze(lab.frozen())
        self.assertEqual(report["first_10"]["label"]["correct"], 4)
        series = report["whole"]["277001"]
        self.assertEqual(series["entries"], [2, 5, 7, 9, 12, 14, 16])
        for method, hits, bad, probes in (
            ("catalogue", 1, 0, 0),
            ("label", 5, 1, 0),
            ("label_confirm_now", 5, 0, 6),
            ("public_change", 5, 0, 12),
            ("cart_units", 3, 0, 16),
            ("cart_precise", 7, 0, 16),
            ("cart_lines", 7, 0, 16),
        ):
            row = series[method]
            self.assertEqual(
                [row[k] for k in ["correct", "false", "miss", "carts"]],
                [hits, bad, 7 - hits, probes],
            )

    def test_budget_sensitivity(self):
        whole = lab.analyze(lab.frozen())["whole"]
        self.assertEqual(whole["277000"]["entries"], [2, 9, 16])
        self.assertEqual(whole["277002"]["entries"], [2, 5, 11, 14, 16])
        self.assertEqual(whole["277002"]["cart_units"]["false"], 1)
        self.assertEqual(lab.entries([1, 1, 1, 3, 2, 2, 2], 2), {4})

    def test_integer_budgets_against_direct_scan(self):
        data = lab.frozen()
        bins = lab.analyze(data)["intervals"]
        first, holdout = (s["rows"] for s in data["shops"])
        truth = [r["carts"][1]["total"] for r in holdout]
        rounded = [sum(q * p for q, p, _ in r["carts"][0]["lines"]) for r in first]
        labels = [lab.display_total(r) for r in first]
        missed = []
        for cap in range(min(truth), max(truth)):

            def crossing(seq, threshold=cap):
                inside = [p <= threshold for p in seq]
                return {
                    i for i in range(1, len(seq)) if inside[i] and not inside[i - 1]
                }

            actual = crossing(truth)
            if actual - crossing(rounded):
                missed.append(cap)
            (group,) = [r for r in bins if r[0] <= cap <= r[1]]
            self.assertEqual(
                (
                    len(actual),
                    len(actual & crossing(labels)),
                    len(actual & crossing(rounded)),
                ),
                (group[2], group[4], group[5]),
            )
        self.assertEqual(missed, [277001])
