"""Only --live opens the isolated store. Ordinary unit tests require no Woo runtime."""

import hashlib
import json
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from optional import catch_renew_dropline_woo as w

OUT = (
    Path(__file__).resolve().parents[1]
    / "results/measured/catch-renew-dropline-woo.json"
)


def ms():
    return time.time_ns() // 1000000


def run():
    doc = {"sources": w.sources(), "steps": []}
    start = ms()
    with w.shop() as merchant, ThreadPoolExecutor(5) as pool:
        doc["startup"] = ms() - start

        def call(op, amount=None):
            begin = ms()
            r = merchant.edit(amount) if op == "edit" else getattr(merchant, op)()
            return {"begin": begin, "result": r, "end": ms()}

        for i, x in enumerate(
            (120000, 105000, 95000, 120000, 100000, 110000, 120000, 100000)
        ):
            checks = [
                pool.submit(call, op)
                for op in ("quote", "read", "quote")[: (0 if i < 3 else 3)]
            ]
            edit = call("edit", x)
            parallel = [job.result() for job in checks]
            read = call("read")
            quote = call("quote")
            doc["steps"].append(
                {"edit": edit, "parallel": parallel, "read": read, "quote": quote}
            )
            print(
                i,
                x,
                [
                    (r["end"] - r["begin"], r["result"]["amount"])
                    for r in (edit, read, quote, *parallel)
                ],
                flush=True,
            )
    return doc


PIN = "e077ad43b740c166b9d7bfc8f82bf7024ad1140eae0270152a80c92f03637181"
PRICES = (120000, 105000, 95000, 120000, 100000, 110000, 120000, 100000)


def verify_capture(doc):
    if doc["sources"] != w.sources():
        raise ValueError("source drift")
    previous = 120000
    previous_end = 0
    for i, (price, row) in enumerate(zip(PRICES, doc["steps"], strict=True)):
        edit = row["edit"]
        parallel = row["parallel"]
        read = row["read"]
        cart = row["quote"]
        if len(parallel) != (0 if i < 3 else 3):
            raise ValueError("parallel checks")
        for mode, req in zip(
            ("save", "read", "quote", "quote", "read", "quote")[: 3 + len(parallel)],
            (edit, read, cart, *parallel),
            strict=True,
        ):
            result = w.verify(mode, req["result"], price)
            if (
                not previous_end
                <= req["begin"]
                <= result["begin"]
                <= result["end"]
                <= req["end"]
            ):
                raise ValueError("time order")
            if result["amount"] not in (price, previous):
                raise ValueError("unknown amount")
        if (
            max(r["end"] for r in (edit, *parallel)) > read["begin"]
            or read["end"] > cart["begin"]
        ):
            raise ValueError("fresh process boundary")
        if any(r["result"]["amount"] != price for r in (edit, read, cart)):
            raise ValueError("fresh quote mismatch")
        if read["result"]["html"] != edit["result"]["html"]:
            raise ValueError("markup drift")
        previous = price
        previous_end = cart["end"]


class DropLineShop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = OUT.read_bytes()
        if hashlib.sha256(raw).hexdigest() != PIN:
            raise ValueError("unexpected measurement")
        cls.doc = json.loads(raw)
        verify_capture(cls.doc)

    def test_clock_and_fresh_quotes(self):
        self.assertEqual(self.doc["startup"], 5555)
        rows = self.doc["steps"]
        self.assertEqual(
            [s["edit"]["end"] - s["edit"]["begin"] for s in rows],
            [162, 164, 160, 192, 189, 174, 188, 217],
        )
        self.assertEqual([s["quote"]["result"]["amount"] for s in rows], list(PRICES))
        self.assertEqual(sum(len(r["parallel"]) for r in rows), 15)

    def test_concurrent_processes_did_overlap(self):
        overlaps = 0
        for i, row in enumerate(self.doc["steps"][3:], 3):
            edit = row["edit"]["result"]
            c1, read, c2 = (r["result"] for r in row["parallel"])
            self.assertEqual(
                [c1["amount"], read["amount"], c2["amount"]],
                [PRICES[i], PRICES[i - 1], PRICES[i]],
            )
            for cart in (c1, c2):
                if max(cart["begin"], edit["begin"]) < min(cart["end"], edit["end"]):
                    overlaps += 1
        self.assertEqual(overlaps, 10)

    def test_invalid_edit_refused_before_dispatch(self):
        for x in (0, -1, True, 1.5, 1000000000, "120000", None):
            with self.assertRaises(ValueError):
                w.Merchant.edit(None, x)

    def test_price_and_clock_tamper(self):
        sample = self.doc["steps"][0]["edit"]["result"]
        for changes in (
            {"begin": True},
            {"begin": 0},
            {"end": sample["begin"] - 1},
            {"html": "changed"},
            {"amount": 1000},
            {"extra": 0},
        ):
            with self.assertRaises(ValueError):
                w.verify("save", sample | changes, 120000)


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        verify_capture(run())
    else:
        unittest.main()
