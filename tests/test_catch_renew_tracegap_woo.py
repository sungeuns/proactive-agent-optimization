"""Seller side observation checks. No live shop or PHP dependencies."""

import unittest
from collections import Counter

from optional import catch_renew_tracegap_woo as gap


class WooTraceGapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scores = gap.audit(gap.read())

    def test_observers(self):
        for name, expected in {
            "product": (56, 12, 8, 4, 4),
            "expanded": (80, 16, 4, 0, 4),
            "end": (80, 8, 0, 8, 0),
            "expandedEnd": (106, 16, 2, 0, 2),
            "explicit": (120, 16, 0, 0, 0),
            "compact": (120, 16, 0, 0, 0),
        }.items():
            with self.subTest(name=name):
                result = self.scores["all"][name]
                self.assertEqual((result["rows"], result["writes"]), (40, 120))
                self.assertEqual(result["covered"], result["matched"])
                self.assertEqual(
                    tuple(result[k] for k in ("covered", "tp", "fp", "fn", "stale")),
                    expected,
                )
        carts = self.scores["carts"]
        self.assertEqual(
            (carts["ok"], carts[gap.woo.OUT], carts[gap.woo.HELD]), (164, 4, 32)
        )

    def test_shutdown_and_stock_transients(self):
        self.assertEqual(self.scores["split"]["end"]["tp"], 8)
        self.assertEqual(self.scores["together"]["end"]["tp"], 0)
        self.assertEqual(self.scores["all"]["explicit"]["transient"], 4)
        self.assertEqual(self.scores["all"]["explicit"]["reads"], 144)
        self.assertEqual(self.scores["all"]["compact"]["transient"], 0)

    def test_order_reversal_per_store(self):
        outcomes = []
        for i, store in enumerate(gap.read()["records"]):
            cases = {}
            for (case, mode), row in zip(
                gap.design.matrix(i), store["rows"], strict=True
            ):
                steps, final = gap.verify_row(row, case, mode)
                for name, signals in gap.POLICIES.items():
                    score = gap.replay(steps, final, signals)
                    cases[case, mode, name] = Counter(
                        {k: v for k, v in score.items() if k not in {"queries", "ns"}}
                    )
            outcomes.append(cases)
        self.assertEqual(outcomes[0], outcomes[1])

    def test_early_quantity_cannot_substitute_for_final_stock(self):
        row = gap.read()["records"][0]["rows"][3]
        steps, final = gap.verify_row(row, "stock", "together")
        first = gap.replay(steps, final, {"quantity"})
        settled = gap.replay(steps, final, {"stock"})
        self.assertEqual((first["covered"], first["matched"]), (2, 1))
        self.assertEqual((settled["covered"], settled["matched"]), (2, 2))

    def test_identity_and_barriers(self):
        for key, replace in [
            ("source", lambda d, r, c: d["sources"].clear()),
            ("version", lambda d, r, c: d["records"][0]["versions"].clear()),
            ("path", lambda d, r, c: r.update(mode="together")),
            ("steps", lambda d, r, c: c["writes"].clear()),
            ("clock", lambda d, r, c: c["carts"][0].update(begin=c["writes"][0]["a"])),
            ("phase", lambda d, r, c: c["events"][0].update(phase=True)),
            ("end", lambda d, r, c: c["events"].pop()),
            ("snapshot", lambda d, r, c: c["events"][0].update(stock=True)),
            ("total", lambda d, r, c: c["carts"][0]["receipt"].update(total=100000)),
            ("cart", lambda d, r, c: r["after"]["receipt"].update(shipping=0)),
        ]:
            with self.subTest(key=key):
                data = gap.read()
                row = data["records"][0]["rows"][0]
                replace(data, row, row["calls"][0])
                with self.assertRaises(ValueError):
                    gap.audit(data)

    def test_held_high_is_not_a_new_discount(self):
        self.assertIsNone(gap.evidence([(0, 100001), (1, None), (2, 100000)], 100000))
        self.assertEqual(gap.evidence([(0, 100001), (1, None), (2, 100001)], 100000), 2)
        for total in [None, 100001]:
            self.assertIsNone(gap.evidence([(0, 100001)], total))

    def test_held_and_zero_distinct(self):
        data = gap.read()
        row = data["records"][0]["rows"][6]
        row["calls"][0]["carts"][0]["receipt"]["error"] = gap.woo.OUT
        with self.assertRaises(ValueError):
            gap.audit(data)

    def test_real_minute_expiry_needs_recheck(self):
        record = gap.read_expiry()
        score = gap.audit_expiry(record)
        self.assertEqual(score["carts"], [100000, None, 100001, 100000])
        self.assertTrue(score["guestEligible"])
        self.assertFalse(score["explicit"])
        self.assertTrue(score["explicitPlusIdleEnd"])
        record["idle"]["after"]["at"] = record["start"]["at"] + 59000
        with self.assertRaises(ValueError):
            gap.audit_expiry(record)


if __name__ == "__main__":
    unittest.main()
