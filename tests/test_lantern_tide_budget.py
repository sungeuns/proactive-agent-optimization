"""Counterfactual correctness, information separation and oracle coverage."""

import unittest
from copy import deepcopy

from optional import lantern_tide_budget as b


class Budget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = b.t.load()
        cls.summary = b.replay(cls.doc)

    def test_record_and_upper_bound(self):
        x = self.summary
        self.assertEqual(
            (x["cases"], x["unavailable"], x["conflict_pairs"], x["mixed_pairs"]),
            (960, 6, 129, 6),
        )
        self.assertEqual(
            x["cases"] - x["unavailable"] - x["conflict_pairs"], x["one_cart_upper"]
        )
        self.assertEqual(x["policies"]["possible"][0]["correct"], x["one_cart_upper"])
        self.assertEqual(
            (b.t.lab.ROOT / b.NAME).read_bytes(), b.t.lab.h.lab.canonical(x)
        )

    def test_every_cell_has_evidence(self):
        rows = self.summary["observations"]
        self.assertEqual(len(rows), 16)
        for row in rows:
            self.assertEqual(
                list(b.forecast(row["price"], row["before_coupon"], row["sku"])),
                row["totals"],
            )
            for n in row["cases"]:
                r = self.doc["rows"][n - 1]
                self.assertEqual(r["country"], "JP")
                self.assertEqual(r["basis"], row["before_coupon"])
                self.assertIn(row["sku"], r["prefs"])

    def test_missing_cell_and_conflict(self):
        d = deepcopy(self.doc)
        del d["rows"][10]["truth"][0]
        with self.assertRaises(RuntimeError):
            b.ledger(d)
        d = deepcopy(self.doc)
        d["rows"][2]["truth"][0]["amounts"][3] += 1
        with self.assertRaises(RuntimeError):
            b.ledger(d)

    def test_limits_and_conservation(self):
        for method, rows in self.summary["policies"].items():
            for j, r in enumerate(rows, 1):
                self.assertEqual(r["budget"], j)
                self.assertEqual(r["wrong"], 0)
                self.assertEqual(r["correct"] + r["missed"], 954)
                self.assertLessEqual(r["calls"], 960 * j)
                self.assertEqual(
                    r["correct"],
                    (
                        954
                        if method == "known"
                        else (
                            825
                            if j == 1
                            else (930 if j == 2 and method != "infer" else 954)
                        )
                    ),
                )

    def test_only_paid_cart_reveals_rule(self):
        for mode in ("ranked", "possible", "infer"):

            def run(early, mode=mode):
                seen = []

                def read(i):
                    seen.append(i)
                    return b.forecast(104200, early, i)

                result = b.trace(
                    (51, 53, 52), 104200, 105000, "save", mode, known=None, read=read
                )
                self.assertEqual(tuple(seen), result[0])
                return result

            self.assertEqual(run(True), ((51,), 51))
            self.assertEqual(
                run(False), ((51, 52) if mode == "infer" else (51, 53, 52), 52)
            )
            with self.assertRaises(RuntimeError):
                b.trace(
                    (51, 52), 104200, 105000, "save", mode, known=True, read=self.fail
                )

    def test_unknown_policy_must_not_be_guessed(self):
        with self.assertRaises(RuntimeError):
            b.trace(
                (51, 52), 104200, 105000, "save", "known", known=None, read=self.fail
            )
        with self.assertRaises(RuntimeError):
            b.trace(
                (51, 52),
                104200,
                105000,
                "save",
                "infer",
                known=None,
                read=lambda _: (104200, 94201),
            )

    def test_item_specific_exception_invalidates_inference(self):
        # A different rule for 53 is invisible when the agent skips that item.
        def mixed(i):
            return b.forecast(104200, i == 53, i)

        choices = [
            b.trace((51, 53, 52), 104200, 105000, "save", mode, known=None, read=mixed)[
                1
            ]
            for mode in ("ranked", "infer")
        ]
        self.assertEqual(choices, [53, 52])
