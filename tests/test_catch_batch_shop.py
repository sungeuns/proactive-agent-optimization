"""Validate the guest-cart trial without needing WordPress or a live clock."""

import copy
import json
import tempfile
import unittest
from collections import Counter
from itertools import pairwise, permutations
from pathlib import Path
from statistics import median

from optional import catch_batch_shop as trial


class BatchShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = json.loads(trial.FILE.read_bytes())

    def test_schedule(self):
        self.assertEqual(
            Counter(p for row in trial.ORDER for p in pairwise(row)),
            Counter(permutations(trial.METHODS, 2)),
        )
        for column in zip(*trial.ORDER, strict=True):
            self.assertCountEqual(column, trial.METHODS.keys())

    def test_real_carts(self):
        summary = trial.verify(self.evidence)
        self.assertEqual(len(set(self.evidence["ids"].values())), 100)
        for key, row in summary.items():
            self.assertEqual(
                row["timely"]
                + row["reply_late"]
                + row["late"]
                + row["spent"]
                + row["expired"]
                + row["stale"],
                row["carts"],
            )
            self.assertEqual(row["unissued"] + row["carts"], 400)
            self.assertEqual(row["rest"], 3 * row["carts"] + 4)
            self.assertEqual(row["overlaps"] > 0, trial.METHODS[key][1] == 2)

    def test_catalog_and_orders(self):
        for field in ("ids", "after", "pins"):
            doc = copy.deepcopy(self.evidence)
            doc[field][next(iter(doc[field]))] = None
            with self.assertRaises(ValueError):
                trial.verify(doc)

    def test_reported_counts_and_equal_request_prefixes(self):
        expected = {
            "A": ([16, 16, 16, 14], 202, 2192.5),
            "B": ([20, 18, 20, 16], 250, 1889.5),
            "C": ([40, 40, 38, 39], 487, 1119),
            "D": ([70, 68, 72, 70], 868, 780),
        }
        for key, (counts, calls, prefix) in expected.items():
            rows = [r for r in self.evidence["rows"] if r["method"] == key]
            timings = []
            skus = set()
            for row in rows:
                elapsed = []
                for wave in row["waves"]:
                    for reply in wave["reports"]:
                        delay = reply["received"] - row["slot"]
                        if reply["response"]["status"] == "verified" and delay <= 2500:
                            elapsed.append(delay)
                            skus.add(reply["cart"]["sku"])
                timings.append(elapsed)
            self.assertEqual([len(t) for t in timings], counts)
            self.assertEqual(sum(trial.score(r)["rest"] for r in rows), calls)
            self.assertEqual(median(t[13] for t in timings), prefix)
            if key in ("C", "D"):
                self.assertEqual(
                    median(t[37] for t in timings), 2410.5 if key == "C" else 1494
                )
            if key == "D":
                self.assertEqual(len(skus), 72)

    def test_receipt_boundary(self):
        row = copy.deepcopy(self.evidence["rows"][0])
        row["waves"] = row["waves"][:1]
        reply = row["waves"][0]["reports"][0]
        self.assertEqual(reply["response"]["status"], "verified")
        reply["received"] = row["slot"] + 2500
        row["stopped"] = reply["received"] + 1
        self.assertEqual(trial.score(row)["timely"], 1)
        reply["received"] += 1
        self.assertEqual(trial.score(row)["timely"], 0)
        self.assertEqual(trial.score(row)["reply_late"], 1)
        reply["sent"] = reply["received"]
        with self.assertRaises(ValueError):
            trial.score(row)

    def test_second_visit_after_first_scan_without_any_cart(self):
        # Replay the observed catalog against a separate two-visit policy.
        # No cart evidence is submitted. A scan alone currently spends the SKUs.
        base = 1800000000000
        slots = [base, base + 8000]
        config = trial.cli.example(base)
        config.update(rows=[], allow_catalog=True)
        config["policy"].update(consent=True, skus=trial.SKUS, slots_ms=slots)
        products = json.loads(next(iter(self.evidence["bodies"].values())))
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "trial.db"
            device = trial.cli.agent.device
            device(db, "start", config, clock=lambda: base - 1)
            for slot, expected in zip(slots, (trial.SKUS, []), strict=True):

                def clock(t=slot):
                    return t

                claim = device(db, "take", clock=clock)
                result = device(
                    db,
                    "scan",
                    {
                        "ticket": claim["ticket"],
                        "checked_ms": slot,
                        "products": products,
                    },
                    clock=clock,
                )
                self.assertEqual(result, {"status": "checkouts", "skus": expected})

    def test_price_or_stock_mismatch(self):
        for field, value in (
            ("qty", True),
            ("total", 95000),
            ("stock", False),
            ("fee", 0),
            ("sku", "WX-001"),
        ):
            row = copy.deepcopy(self.evidence["rows"][0])
            row["waves"][0]["reports"][0]["cart"][field] = value
            with self.assertRaises(ValueError):
                trial.score(row)

    def test_two_carts_must_be_distinct_and_complete(self):
        row = self.evidence["rows"][1]
        self.assertEqual(row["method"], "B")
        for truncate in (True, False):
            changed = copy.deepcopy(row)
            reports = changed["waves"][0]["reports"]
            if truncate:
                reports.pop()
            else:
                reports[1] = reports[0]
            with self.assertRaises(ValueError):
                trial.score(changed)

    def test_late_wave_and_unjustified_stop(self):
        row = copy.deepcopy(self.evidence["rows"][0])
        wave = row["waves"][0]
        wave["at"] = row["slot"] + 2501
        with self.assertRaises(ValueError):
            trial.score(row)
        row["waves"] = []
        row["stopped"] = row["scanned"]
        with self.assertRaises(ValueError):
            trial.score(row)


if __name__ == "__main__":
    unittest.main()
