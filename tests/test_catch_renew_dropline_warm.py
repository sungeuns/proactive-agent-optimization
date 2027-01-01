"""Reuse one isolated Store API worker across price reversals, checking every edit."""

import copy
import hashlib
import json
import sys
import time
import unittest
from pathlib import Path
from statistics import median

from optional import catch_renew_dropline_warm as warm

OUT = (
    Path(__file__).resolve().parents[1]
    / "results/measured/catch-renew-dropline-warm.json"
)
PRICES = (
    120000,
    105000,
    95000,
    120000,
    99999,
    100000,
    100000,
    120000,
    105000,
    120000,
    100000,
    100001,
    100000,
    95000,
    120000,
    120000,
)


def ms():
    return time.time_ns() // 1000000


def run():
    doc = {"sources": warm.sources(), "steps": []}
    begin = ms()
    with warm.shop() as shop:
        doc["startup"] = ms() - begin

        def record(action, *args):
            at = ms()
            result = action(*args)
            return {"begin": at, "end": ms(), "result": result}

        for amount in PRICES:
            row = {
                "edit": record(shop.edit, amount),
                "warm": record(shop.quote),
                "again": record(shop.quote),
                "cold": record(shop.oracle),
                "read": record(shop.read),
            }
            print(
                amount,
                [
                    (k, r["result"]["amount"], r["end"] - r["begin"])
                    for k, r in row.items()
                ],
                flush=True,
            )
            if any(r["result"]["amount"] != amount for r in row.values()):
                raise ValueError("cart mismatch")
            doc["steps"].append(row)
    return doc


PIN = "f3c3e71d048544a73cffbaf0c4ce1ec064f40b50855e67a8a2ae42e3a19a7a13"
OPS = {
    "edit": "save",
    "warm": "quote",
    "again": "quote",
    "cold": "quote",
    "read": "read",
}


def check(doc):
    if (
        doc["sources"] != warm.sources()
        or type(doc["startup"]) is not int
        or doc["startup"] <= 0
    ):
        raise ValueError("source drift")
    prev = 0
    spans = {k: [] for k in OPS}
    for amount, row in zip(PRICES, doc["steps"], strict=True):
        if set(row) != set(OPS):
            raise ValueError("missing check")
        for k, op in OPS.items():
            call = row[k]
            result = warm.cold.verify(op, call["result"], amount)
            if result["amount"] != amount:
                raise ValueError("stale amount")
            if (
                not prev
                <= call["begin"]
                <= result["begin"]
                <= result["end"]
                <= call["end"]
            ):
                raise ValueError("clock")
            prev = call["end"]
            spans[k].append(call["end"] - call["begin"])
        if row["edit"]["result"]["html"] != row["read"]["result"]["html"]:
            raise ValueError("price markup")
    return spans


class WarmGuestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = OUT.read_bytes()
        if hashlib.sha256(raw).hexdigest() != PIN:
            raise ValueError("unexpected archive")
        cls.doc = json.loads(raw)
        cls.spans = check(cls.doc)

    def test_changed_and_repeated_prices(self):
        self.assertEqual(len(self.doc["steps"]), 16)
        self.assertEqual(self.doc["startup"], 5404)
        for key in OPS:
            self.assertEqual(
                tuple(r[key]["result"]["amount"] for r in self.doc["steps"]), PRICES
            )
        guests = self.spans["warm"] + self.spans["again"]
        self.assertEqual(
            (len(guests), min(guests), median(guests), max(guests), sum(guests)),
            (32, 6, 8, 11, 257),
        )
        self.assertEqual(
            (
                min(self.spans["cold"]),
                median(self.spans["cold"]),
                max(self.spans["cold"]),
            ),
            (187, 195, 340),
        )

    def test_no_reuse_of_previous_quote(self):
        for key in ("warm", "again", "cold"):
            for index in (1, 5, 6, 12, 15):
                with self.subTest(key=key, index=index):
                    doc = copy.deepcopy(self.doc)
                    doc["steps"][index][key]["result"] = doc["steps"][index - 1][key][
                        "result"
                    ]
                    with self.assertRaises(ValueError):
                        check(doc)

    def test_unsupported_provenance(self):
        for path in (
            "optional/catch_renew_dropline_warm.php",
            "optional/catch_renew_dropline_woo_lab.php",
            "optional/woo/bootstrap.php",
        ):
            doc = copy.deepcopy(self.doc)
            del doc["sources"][path]
            with self.assertRaises(ValueError):
                check(doc)
        doc = copy.deepcopy(self.doc)
        del doc["steps"][1]["cold"]
        with self.assertRaises(ValueError):
            check(doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        print(check(run()))
    else:
        unittest.main()
