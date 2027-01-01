"""Independently reconcile the 24 sequential sales with a fixed expiry."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from itertools import product
from statistics import median

from tests.test_fare import NORMAL, ROOT, affordable, compact, packet, quote, wire

MODES = ("early", "lead", "wait")
ORDER = list(product((4000, 6000), (2000, 1000), MODES))
# Each store's packets recompressed with Node 24.19.0 in ORDER.
GZIP = [
    [178, 180, 181, 178, 180, 180, 178, 178, 178, 178, 178, 178],
    [178, 180, 180, 178, 180, 180, 178, 178, 178, 178, 178, 178],
]


def terms(fee):
    return {"fee": fee, "threshold": 100000}


def published(c):
    return terms(6000 if c["mode"] == "early" else c["final"])


def key(c):
    return c["final"], c["duration"], c["mode"]


def score(runs, deadline, minimum):
    return {
        sku
        for sku, _, first, last, n in runs
        if 0 <= first <= last < deadline
        and n >= (2 if minimum else 1)
        and last - first >= minimum
    }


class FareLate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "results/measured/fare-late.json").read_bytes()
        cls.digest = sha256(raw).hexdigest()
        cls.data = json.loads(raw)

    def cases(self):
        for i, store in enumerate(self.data["stores"]):
            for c in store["cases"]:
                yield i, c

    def test_store_order_control_and_fixed_expiry(self):
        self.assertEqual(
            self.digest,
            "527165800d0069c342da8cea3b2a4bdfdf9ab072ea400272a5605e355c02430c",
        )
        plan = (ROOT / "research/fare-late-plan.ko.md").read_bytes()
        self.assertEqual(self.data["plan"], sha256(plan).hexdigest())
        first, second = self.data["stores"]
        self.assertEqual(first["versions"], second["versions"])
        self.assertEqual(first["browser"], second["browser"])
        self.assertEqual(first["versions"]["wordpress"], "7.2")
        self.assertEqual(first["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(first["versions"]["timezone"], "Asia/Seoul")
        previous = 0
        for i, store in enumerate((first, second)):
            self.assertIs(store["reverse"], bool(i))
            self.assertEqual(store["orders"], 0)
            self.assertEqual(
                [key(c) for c in store["cases"]], ORDER[::-1] if i else ORDER
            )
            for c in store["cases"]:
                self.assertEqual(c["end"], (c["registered"] // 1000 + 9) * 1000)
                self.assertEqual(c["end"] - c["start"], c["duration"])
                self.assertTrue(
                    previous < c["registered"] < c["waiting"] < c["start"] - 1400
                )
                previous = c["start"] + c["screen"]["last"]
                self.assertEqual(c["control"], quote(terms(6000)))
                self.assertEqual(c["after"], NORMAL)

    def test_actual_read_cost_and_release_time(self):
        costs = []
        for i, c in self.cases():
            with self.subTest(store=i, case=key(c)):
                start, mode = c["start"], c["mode"]
                began, finished, rule, (elapsed, size) = c["check"]
                self.assertTrue(start - 1400 <= c["changed"] < c["saved"] < start - 800)
                self.assertLess(c["changed"] - (start - 1400), 10)
                if mode == "early":
                    self.assertTrue(c["waiting"] <= began < finished < start - 1400)
                else:
                    target = start - (800 if mode == "lead" else 0)
                    self.assertTrue(c["saved"] < target <= began < target + 10)
                self.assertEqual(rule, published(c))
                self.assertEqual(size, len(compact(rule)) + 1)
                self.assertGreater(elapsed, 0)
                costs.append(elapsed)
                # Wall-clock stamps have millisecond resolution. The inner
                # monotonic interval excludes starting and returning the read.
                self.assertTrue(-1 <= finished - began - elapsed <= 2)
                r = c["record"]
                self.assertTrue(0 <= r["sent"] - max(0, finished - start) <= 9)
                self.assertLess(r["sent"], c["duration"])
                if mode == "lead":
                    self.assertTrue(104 <= start - finished <= 155)
                if mode == "wait":
                    self.assertTrue(649 <= r["sent"] <= 712)
                self.assertEqual(r["lag"], 0)
                self.assertIs(r["fold"], True)
                self.assertEqual(r["publication"], "json")
                body = packet("json", start, c["end"], rule)
                self.assertEqual(c["packet"], body)
                self.assertEqual(r["bytes"], len(body.encode("ascii")))
                self.assertEqual(r["gzip"], GZIP[i][ORDER.index(key(c))])
                # Every subscription has unselected products and receives
                # the stop event, so the SSE overhead includes its final chunk.
                self.assertEqual(r["publicHttp"], r["bytes"] + 745 + 38)
        self.assertEqual(
            (min(costs), median(costs), max(costs)), (643.214, 653.5055, 703.295)
        )

    def test_cart_selection_and_cancellation_at_deadline(self):
        for i, c in self.cases():
            with self.subTest(store=i, case=key(c)):
                r = c["record"]
                items = list(affordable(quote(published(c))))
                (check,) = r["checks"]
                self.assertEqual(check["items"], items)
                saved, closed = r["saves"][0]
                self.assertEqual(closed, 0)
                self.assertTrue(r["sent"] <= saved <= check["at"] < c["duration"] - 50)
                requested, finished, rows = c["cart"]
                self.assertTrue(c["start"] + check["at"] <= requested < c["end"])
                self.assertLess(requested, finished)
                self.assertEqual(isinstance(rows, dict), key(c) == (4000, 1000, "wait"))
                if isinstance(rows, dict):
                    # A failed post-expiry lookup is not a price observation.
                    self.assertEqual(set(rows), {"rejected"})
                    self.assertIs(rows["rejected"], True)
                    self.assertGreaterEqual(finished, c["end"])
                else:
                    self.assertLess(finished, c["end"])
                    actual = quote(terms(c["final"]))
                    self.assertEqual(rows, [row for row in actual if row[0] in items])
                if finished >= c["end"]:
                    self.assertEqual(r["calls"], [])
                    receipt = {
                        "count": len(items),
                        "reuse": False,
                        "cancelled": True,
                        "request": wire(items, [], c["start"])["request"],
                        "response": 0,
                    }
                else:
                    receipt = wire(items, rows, c["start"])
                self.assertEqual(r["wire"], [receipt])
                self.assertEqual(len(r["saves"]), 2 + len(r["calls"]))
                stopped, count = r["saves"][-1]
                self.assertGreaterEqual(stopped, c["duration"])
                self.assertEqual(count, 25)

    def test_shipping_approval_commit_and_visible_amounts(self):
        for i, c in self.cases():
            with self.subTest(store=i, case=key(c)):
                r, screen = c["record"], c["screen"]
                limit, gap = c["duration"], screen["maxGap"]
                self.assertTrue(0 <= screen["first"] <= gap <= 24)
                self.assertTrue(limit + 120 <= screen["last"] <= screen["frames"] * gap)
                self.assertTrue(limit - 60 <= screen["cleared"] < limit)
                self.assertEqual((screen["late"], screen["remaining"]), (0, 0))
                _, finished, rows = c["cart"]
                if finished >= c["end"]:
                    self.assertEqual(
                        (c["display"], screen["writes"], screen["runs"]), ([], [], [])
                    )
                    continue
                published_totals = affordable(quote(published(c)))
                approved = [
                    [sku, price, total, published_totals[sku], fee]
                    for sku, price, total, fee in rows
                    if int(price) <= 98000 and int(fee) <= 6000 and int(total) <= 101000
                ]
                self.assertEqual(c["display"], approved)
                (call,) = r["calls"]
                self.assertEqual(call["items"], [row[0] for row in approved])
                saved, closed = r["saves"][1]
                self.assertEqual(closed, len(approved))
                self.assertTrue(
                    finished - c["start"]
                    <= saved
                    <= call["at"]
                    <= call["ready"]
                    < limit
                )
                expected = call["items"] if call["ready"] < limit - 60 else []
                self.assertEqual([w[0] for w in screen["writes"]], expected)
                self.assertEqual([run[0] for run in screen["runs"]], expected)
                stamps = {}
                totals = {sku: f"{int(t):,}원" for sku, _, t, _, _ in approved}
                for sku, value, at in screen["writes"]:
                    self.assertNotIn(sku, stamps)
                    self.assertEqual(value, totals[sku])
                    self.assertTrue(call["ready"] <= at < screen["cleared"])
                    stamps[sku] = at
                seen = set()
                for sku, value, first, last, frames in screen["runs"]:
                    self.assertNotIn(sku, seen)
                    seen.add(sku)
                    self.assertEqual(value, totals[sku])
                    self.assertTrue(stamps[sku] <= first <= last <= screen["cleared"])
                    self.assertTrue(1 <= frames <= screen["frames"])
                    self.assertLessEqual(last - first, (frames - 1) * gap)
                    self.assertLessEqual(first - stamps[sku], gap + 1)
                    self.assertLessEqual(screen["cleared"] - last, gap + 1)

    def test_one_second_wait_failures_by_stage(self):
        for i, c in self.cases():
            if c["mode"] != "wait" or c["duration"] != 1000:
                continue
            with self.subTest(store=i, case=key(c)):
                if c["final"] == 4000:
                    self.assertEqual(c["cart"][1] - c["end"], (15, 19)[i])
                    self.assertEqual(c["record"]["calls"], [])
                    continue
                (call,) = c["record"]["calls"]
                self.assertEqual(call["ready"], (878, 957)[i])
                self.assertEqual(len(c["display"]), 5)
                spans = [b - a for _, _, a, b, _ in c["screen"]["runs"]]
                self.assertEqual(spans, [] if i else [50] * 5)

    def test_reach_including_selective_and_late_misses(self):
        # The final denominator comes from the known schedule and prices.
        # The middle-fee control is not a live cart for unrequested products.
        totals = {mode: Counter() for mode in MODES}
        for _, c in self.cases():
            eligible = set(affordable(quote(terms(c["final"]))))
            self.assertEqual(len(eligible), 20 if c["final"] == 4000 else 5)
            # Requests include the expired lookups for which no cart rows exist.
            selected = {
                sku for check in c["record"]["checks"] for sku in check["items"]
            }
            runs = c["screen"]["runs"]
            one, typical, long = [
                score(runs, c["duration"], ms) for ms in (0, 200, 500)
            ]
            self.assertTrue(long <= typical <= one <= selected <= eligible)
            totals[c["mode"]].update(
                eligible=len(eligible),
                checked=len(selected),
                filtered=len(eligible - selected),
                missed=len(selected - typical),
                one=len(one),
                visible=len(typical),
                sustained=len(long),
            )
        # Each mode has its own eight events. Late cancellations remain in
        # the denominator even when a fee receipt never reached the device.
        fields = (
            "eligible",
            "checked",
            "filtered",
            "missed",
            "one",
            "visible",
            "sustained",
        )
        expected = {
            "early": (100, 40, 60, 0, 40, 40, 40),
            "lead": (100, 100, 0, 0, 100, 100, 100),
            "wait": (100, 100, 0, 50, 55, 50, 50),
        }
        for mode, counts in expected.items():
            self.assertEqual(totals[mode], dict(zip(fields, counts, strict=True)))

    def test_boundaries(self):
        for first, last, n, minimum, expected in (
            (799, 799, 1, 0, True),
            (799, 999, 1, 200, False),
            (800, 999, 13, 200, False),
            (799, 999, 13, 200, True),
            (800, 1000, 13, 200, False),
            (499, 999, 31, 500, True),
        ):
            runs = [["A", "99,000원", first, last, n]]
            self.assertIs(bool(score(runs, 1000, minimum)), expected)
