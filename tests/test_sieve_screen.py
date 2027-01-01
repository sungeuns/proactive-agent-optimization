"""Audit the isolated seller, buyer and display evidence using the earlier Gauge carts."""

import json
import unittest
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAUGE = ROOT / "results/measured/gauge-store.json"
GAUGE_PIN = "2299a634f15ef04fca6e78a3faa15739f2f5f02040c2c499d982ea965de582fc"
CAP = {f"X{i:02d}": 10000 + i for i in range(48)}
BUDGET = 10000
WINDOW = 4000


def truth(case, store):
    # The original fixture used different unit prices but identical flat shipping
    # and packing rules for one item in this zone. Do not read the new full arm.
    charges = store["cases"][case["scene"]]["api"]["rows"]["63122"]
    result = {}
    for sku, unit, *_ in case["items"]:
        shipping, extra, _ = charges[sku]
        result[sku] = [shipping, extra, unit + shipping + extra]
    return result


def calendar(prices, cap):
    """Union of first two chances across every budget which can change that set."""
    due = set()
    for limit in set(prices):
        if limit <= cap:
            affordable = [t for t, price in enumerate(prices) if price <= limit]
            due.update(affordable[:2])
    return due


def alternatives(history, key, unit, possible, limit):
    # Vary this one unknown fee, holding every other fee fixed at its actual value.
    # Replace the same key at *every* earlier appearance, even when no cart was
    # opened then. Two possible current outputs force a quote by this deadline.
    outcomes = set()
    for fee in possible:
        price = unit + fee
        prior = [p + fee if k == key else actual for k, p, actual in history]
        earlier = sum(v <= price for v in prior)
        outcomes.add(price if price <= limit and earlier < 2 else None)
    return outcomes


def required(cases, receipts, mode):
    domains = {}
    histories = defaultdict(list)
    for t, (case, actual) in enumerate(zip(cases, receipts, strict=True)):
        active = {}
        for sku, unit, lo, hi, token in case["items"]:
            key = {
                "none": (t, sku),
                "sku": (sku, token),
                "shared": token,
            }[mode]
            possible = set(range(lo, hi + 1))
            domains.setdefault(key, possible).intersection_update(possible)
            active[sku] = (key, unit)
        # All bounds of this tick are public before the first selection.
        choices = {}
        for sku, (key, unit) in sorted(active.items()):
            outputs = alternatives(histories[sku], key, unit, domains[key], CAP[sku])
            if len(outputs) > 1:
                choices.setdefault(key, sku)
        for key, sku in choices.items():
            observed = sum(actual[sku][:2])
            domains[key].intersection_update({observed})
        for sku, (key, unit) in active.items():
            if sum(actual[sku][:2]) not in domains[key]:
                raise AssertionError("Inconsistent public fee guarantee")
            histories[sku].append((key, unit, actual[sku][2]))
        yield list(choices.values())


class QuoteAudit(unittest.TestCase):
    def test_simultaneous_tightening_and_distinct_version_scopes(self):
        cases = [
            {"items": [["X00", 9998, 1, 2, "a"], ["X01", 9999, 2, 3, "a"]]},
            {"items": [["X00", 9998, 1, 3, "a"], ["X01", 9999, 1, 3, "a"]]},
        ]
        actual = [{"X00": [2, 0, 10000], "X01": [2, 0, 10001]}] * 2
        both = ["X00", "X01"]
        self.assertEqual(list(required(cases, actual, "shared")), [[], []])
        self.assertEqual(list(required(cases, actual, "sku")), [both, []])
        self.assertEqual(list(required(cases, actual, "none")), [both, both])

    def test_missing_quote_even_if_the_actual_fee_causes_silence(self):
        rows = [["X00", 10000, 2, 5, "a"], ["X01", 9999, 2, 5, "a"]]
        actual = {"X00": [5, 0, 10005], "X01": [5, 0, 10004]}
        self.assertEqual(
            list(required([{"items": rows}], [actual], "shared")), [["X01"]]
        )


class SieveScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from optional import sieve as lab

        cls.lab = lab
        cls.raw = lab.load()
        cls.reference = json.loads(GAUGE.read_bytes())["shops"]

    def stores(self):
        for shop, old in zip(self.raw["shops"], self.reference, strict=True):
            cases = shop["cases"]
            receipts = [truth(case, old) for case in cases]
            yield shop, old, cases, receipts

    def test_fee_contract_and_all_shop_events(self):
        self.assertEqual(sha256(GAUGE.read_bytes()).hexdigest(), GAUGE_PIN)
        self.assertEqual(len(self.raw["shops"]), 2)
        order = []
        for j, (shop, old, cases, receipts) in enumerate(self.stores()):
            self.assertIs(shop["swap"], bool(j))
            self.assertTrue(shop["browser"])
            self.assertEqual(
                shop["versions"]["woocommerce"], old["versions"]["woocommerce"]
            )
            order.append([c["scene"] for c in cases])
            self.assertEqual(
                Counter(order[-1]), Counter(old["cases"].keys()) + Counter(same=3)
            )
            fees = {}
            for t, (case, actual) in enumerate(zip(cases, receipts, strict=True), 1):
                self.assertEqual([r[0] for r in case["items"]], list(CAP))
                self.assertEqual(case["seller"]["full"][2], actual)
                steps = sum(k <= t for k in (3, 6, 9, 12, 15))
                offsets = (
                    0,
                    -9 * steps,
                    -18 if t in (2, 6, 10, 14) else 0,
                    5 * steps,
                    -48 if t in range(5, 10) else 0,
                    -64 if t in (13, 14, 15, 16) else 0,
                )
                for i, (sku, unit, lo, hi, token) in enumerate(case["items"]):
                    self.assertEqual(unit, 9700 + i + offsets[i % 6])
                    fee = actual[sku][2] - unit
                    self.assertEqual(token, "base" if fee == 301 else case["scene"])
                    self.assertEqual((lo, hi), (241, 290) if fee < 290 else (290, 310))
                    self.assertTrue(lo <= fee <= hi)
                    self.assertEqual(fees.setdefault(token, fee), fee)
        self.assertEqual(order[0], order[1][::-1])

    def test_exact_required_quote_sets_and_invoice_values(self):
        for j, (_, _, cases, receipts) in enumerate(self.stores()):
            jobs = [{"full": actual} for actual in receipts]
            for mode in ("none", "sku", "shared"):
                for t, keys in enumerate(required(cases, receipts, mode)):
                    if keys:
                        jobs[t][mode] = {sku: receipts[t][sku] for sku in keys}
            self.assertEqual(
                [
                    sum(len(r.get(m, {})) for r in jobs)
                    for m in ("full", "none", "sku", "shared")
                ],
                [[768, 477, 327, 12], [768, 425, 269, 13]][j],
            )
            for t, case in enumerate(cases):
                self.assertEqual(set(case["seller"]), set(jobs[t]))
                for mode, (begin, end, quotes) in case["seller"].items():
                    self.assertTrue(
                        case["start"] <= begin < end < case["start"] + WINDOW
                    )
                    self.assertEqual(quotes, jobs[t][mode])
                    self.assertEqual(list(quotes), list(jobs[t][mode]))

    def test_calendar_first_and_retry_buyer_carts_and_visible_duration(self):
        for j, (_, _, cases, receipts) in enumerate(self.stores()):
            issued = [[] for _ in cases]
            buyers = [{} for _ in cases]
            for sku, cap in CAP.items():
                prices = [invoice[sku][2] for invoice in receipts]
                for t in calendar(prices, cap):
                    issued[t].append([sku, prices[t]])
                due = [t for t, total in enumerate(prices) if total <= BUDGET]
                for label, turns in (
                    ("json", due[:1]),
                    ("table", due[:1]),
                    ("retry", due[1:2]),
                ):
                    for t in turns:
                        buyers[t].setdefault(label, {})[sku] = receipts[t][sku]
            self.assertEqual(sum(map(len, issued)), (231, 189)[j])
            self.assertEqual(
                [
                    sum(len(b.get(m, {})) for b in buyers)
                    for m in ("json", "table", "retry")
                ],
                [[47, 47, 44], [48, 48, 41]][j],
            )
            seen = set()
            for t, case in enumerate(cases):
                self.assertEqual(case["issued"], issued[t])
                self.assertEqual(set(case["buyer"]), set(buyers[t]))
                ready = max(end for _, end, _ in case["seller"].values())
                expected = {}
                for label, (begin, end, invoices) in case["buyer"].items():
                    self.assertTrue(ready <= begin < end < case["start"] + WINDOW)
                    self.assertEqual(invoices, buyers[t][label])
                    for sku, (_, _, total) in invoices.items():
                        expected[f"{label}.{sku}"] = (
                            f"{total:,}원",
                            end - case["start"],
                        )
                screen = case["screen"]
                self.assertEqual((screen["remaining"], screen["late"]), (0, 0))
                self.assertEqual(len(screen["runs"]), len(expected))
                self.assertEqual({run[0] for run in screen["runs"]}, set(expected))
                for label, value, start, end, frames in screen["runs"]:
                    self.assertNotIn(label, seen)
                    seen.add(label)
                    text, confirmed = expected[label]
                    self.assertEqual(value, text)
                    self.assertTrue(confirmed <= start <= end < WINDOW)
                    self.assertTrue(1 < frames <= screen["frames"])
                    self.assertTrue(
                        500 <= end - start <= (frames - 1) * screen["maxGap"]
                    )

    def test_validator_rejects_tampered_cart_price_buyer_and_short_display(self):
        for defect in ("missing", "fee", "issued", "retry", "screen"):
            with self.subTest(defect=defect):
                data = deepcopy(self.raw)
                cases = data["shops"][0]["cases"]
                if defect == "missing":
                    jobs = next(c["seller"] for c in cases if "sku" in c["seller"])
                    jobs["sku"][2].popitem()
                elif defect == "fee":
                    row = cases[0]["seller"]["full"][2]["X00"]
                    row[0] -= 1
                    row[1] += 1
                elif defect == "issued":
                    next(c["issued"] for c in cases if c["issued"])[0][1] += 1
                elif defect == "retry":
                    next(c["buyer"] for c in cases if "retry" in c["buyer"]).pop(
                        "retry"
                    )
                else:
                    run = next(
                        c["screen"]["runs"][0] for c in cases if c["screen"]["runs"]
                    )
                    run[3] = run[2] + 499
                with self.assertRaises(ValueError):
                    self.lab.check(data)
