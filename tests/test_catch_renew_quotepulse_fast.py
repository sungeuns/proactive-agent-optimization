"""Re-read the rapid trials without importing their generator or scorer."""

import json
import re
import unittest
from hashlib import sha256
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "results/measured"
FAST = "14dedfeabc590e49dc288007a88a2307df89f3dedfb8bc6fe5b8c98c651db88d"
REFRESH = "370b44ea5785fc1a149c45be1e9159d0286c8944574702f94096069fdd8ae94e"
FIRST = [0, 4, 5, 5, 0, 16, -9, 6, 4, 9, 2, 14, 0, 19, 1, 1, 5, -15, 4, 13]
EXTRA = [0, 23, 4, -6, 7, 18, 3, 21, 0, 8, 0, 17]
CAP = 280000
LIMIT = 500000


def expected(pct):
    # Negative percentages are a promotion for exactly one unit of A.
    unit = 96000 if pct <= 0 else (96000 * (100 - pct)) // 100
    return unit * 2 + 97000


def entries(amounts):
    return {i for i in range(1, len(amounts)) if amounts[i] <= CAP < amounts[i - 1]}


def classify(seen, truth, due, ack_us, stamp, deadline):
    if seen is None:
        return "absent"
    if ack_us >= LIMIT or stamp >= deadline:
        return "late"
    if due and truth == seen:
        return "hit"
    return "false"


class QuotePulseFast(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def read(name, pin):
            data = (DATA / f"catch-renew-quotepulse-{name}.json").read_bytes()
            if sha256(data).hexdigest() != pin:
                raise AssertionError("Unrecognized measurement")
            return json.loads(data)

        cls.immediate = read("fast", FAST)
        cls.refreshed = read("refresh", REFRESH)

    def test_profile_and_two_tails(self):
        for data, plan in [(self.immediate, FIRST), (self.refreshed, FIRST + EXTRA)]:
            self.assertEqual(data["plan"], plan)
            self.assertEqual(data["cap"], CAP)
            self.assertEqual([shop["tables"] for shop in data["shops"]], [False, True])
            for shop in data["shops"]:
                self.assertEqual(shop["versions"], ["7.2", "11.4.1", "2.6.18", "8.5.4"])
                self.assertEqual(len(shop["samples"]), len(plan))
        self.assertEqual(self.immediate["script"], self.refreshed["script"])

    def assert_cart(self, cart, reverse):
        a, b = cart["lines"]
        self.assertEqual(b, [1, 97000, 97000])
        self.assertEqual(a, [2, a[1], 2 * a[1]])
        self.assertIn(a[1], range(960, 96001, 960))
        self.assertEqual(cart["raw"], [[6, a[1] * 1000000], [6, 97000000000]])
        value = a[2] + b[2]
        self.assertEqual(cart["total"], value)
        self.assertEqual(cart["steps"], [97000 if reverse else a[2], value])

    def test_orders_and_ground_truth(self):
        for data in (self.immediate, self.refreshed):
            for shop in data["shops"]:
                for pct, m in zip(data["plan"], shop["samples"], strict=True):
                    self.assertEqual(m["row"]["units"], [96000, 97000])
                    self.assert_cart(m["ref"], not shop["tables"])
                    self.assert_cart(m["row"]["cart"], shop["tables"])
                    self.assertEqual(m["ref"]["total"], expected(pct))

    def test_deadline_is_exclusive_and_price_exact(self):
        for seen, due, ack, stamp, expected_status in (
            (279400, True, 499999, 999, "hit"),
            (279400, True, 500000, 999, "late"),
            (279400, True, 499999, 1000, "late"),
            (279399, True, 499999, 999, "false"),
            (279400, False, 499999, 999, "false"),
            (None, True, 499999, 999, "absent"),
        ):
            self.assertEqual(
                classify(seen, 279400, due, ack, stamp, 1000), expected_status
            )

    def test_immediate_tracks_previous_saved_rule(self):
        actual = [expected(p) for p in FIRST]
        changes = [i + 1 for i in entries(actual)]
        self.assertEqual(sorted(changes), [3, 6, 8, 10, 12, 14, 17, 20])
        for shop in self.immediate["shops"]:
            rows = shop["samples"]
            observed = [m["row"]["cart"]["total"] for m in rows]
            self.assertEqual(observed, [289000, *actual[:-1]])
            equal = [i + 1 for i in range(20) if actual[i] == observed[i]]
            self.assertEqual(equal, [1, 4, 16])
            shown = {i + 1 for i, m in enumerate(rows) if "agent" in m["view"]["seen"]}
            self.assertEqual(shown, {4, 7, 9, 11, 13, 15, 18})
            self.assertEqual([i for i in sorted(shown) if actual[i - 1] <= CAP], [4])
            self.assertTrue(shown.isdisjoint(changes))

    def test_browser_reads_before_deadline_and_clears(self):
        for data in (self.immediate, self.refreshed):
            for shop in data["shops"]:
                prior = 0
                for m in shop["samples"]:
                    before, read, ack, post = m["us"]
                    self.assertTrue(0 < before <= read <= ack <= post)
                    self.assertGreaterEqual(post, 600000)
                    self.assertGreater(m["deadline"], prior)
                    prior = m["deadline"]
                    view = m["view"]
                    self.assertEqual(view["foreground"], "visible")
                    self.assertEqual(view["after"], {})
                    start = m["deadline"] - 500
                    wall_us = (view["stamp"] - start) * 1000
                    self.assertLessEqual(read - 2000, wall_us)
                    self.assertLessEqual(wall_us, ack + 2000)
                    if view["seen"]:
                        self.assertLess(ack, LIMIT)
                        self.assertLess(view["stamp"], m["deadline"])
                    self.assertEqual(view["seen"], m["show"])

    def test_inbox_is_based_on_quoted_not_reference_prices(self):
        for data in (self.immediate, self.refreshed):
            for shop in data["shops"]:
                samples = shop["samples"]
                quoted = [m["row"]["cart"]["total"] for m in samples]
                starts = entries(quoted)
                for i, m in enumerate(samples):
                    event = m["result"]
                    self.assertEqual(event["rev"], i + 1)
                    self.assertEqual(event["status"], "confirmed" if i else "baseline")
                    self.assertEqual(event["entered"], ["local"] if i in starts else [])
                    self.assertEqual(event["withdrawn"], [])
                    price = quoted[i]
                    desired = {"agent": price, "copy": price} if i in starts else {}
                    self.assertEqual(m["show"], desired)
                    if price > CAP:
                        self.assertEqual(event["inbox"], {})
                    else:
                        inbox = event["inbox"]
                        self.assertEqual(set(inbox), {"local"})
                        self.assertEqual(inbox["local"]["basket_minor"], price)
                        issued = inbox["local"]["until"] - 60000
                        start = m["deadline"] - 500
                        self.assertLess(start, issued)
                        self.assertLessEqual(issued, m["view"]["stamp"])
                        self.assertLessEqual(
                            abs((issued - start) * 1000 - m["us"][1]), 2000
                        )

    def assert_public(self, shop, applied):
        for pct, m in zip(applied, shop["samples"], strict=True):
            row = m["row"]
            discounted = 960 * (100 - abs(pct))
            prices = [
                [
                    int(v.replace(",", ""))
                    for v in re.findall(r"</span>([0-9,]+)</bdi>", fragment)
                ]
                for fragment in row["html"]
            ]
            self.assertEqual(
                prices, [[96000, discounted] if pct < 0 else [96000], [97000]]
            )
            rule = ""
            if pct and shop["tables"]:
                rule = f"Title Range Discount QuotePulse local {1 if pct < 0 else 2} {abs(pct)}% &#8361;{discounted:,}"
            self.assertEqual(row["surface"], rule)

    def test_public_markup_vs_quoted_units(self):
        for shop in self.immediate["shops"]:
            self.assert_public(shop, [0, *FIRST[:-1]])
        for shop in self.refreshed["shops"]:
            self.assert_public(shop, FIRST + EXTRA)

    def test_pairwise_reference_and_extra_steps(self):
        for immediate, refreshed in zip(
            self.immediate["shops"], self.refreshed["shops"], strict=True
        ):
            fresh = refreshed["samples"]
            for old, new in zip(immediate["samples"], fresh[:20], strict=True):
                self.assertEqual(old["ref"], new["ref"])
            # The refreshed cart must also validate the 12 steps absent from the immediate run.
            for m in fresh:
                self.assertEqual(m["row"]["cart"]["total"], m["ref"]["total"])
                self.assertEqual(m["row"]["cart"]["lines"], m["ref"]["lines"])
                self.assertEqual(m["row"]["cart"]["raw"], m["ref"]["raw"])

    def test_strict_entry_by_method_and_holdout(self):
        for trial in (self.immediate, self.refreshed):
            prices = list(map(expected, trial["plan"]))
            due = entries(prices)
            self.assertEqual(
                sorted(i + 1 for i in due if i < 20), [3, 6, 8, 10, 12, 14, 17, 20]
            )
            if trial is self.refreshed:
                self.assertEqual(
                    sorted(i + 1 for i in due if i >= 20), [22, 25, 28, 30, 32]
                )
            for shop in trial["shops"]:
                for method in ("copy", "agent"):
                    results = []
                    for i, m in enumerate(shop["samples"]):
                        view = m["view"]
                        results.append(
                            classify(
                                view["seen"].get(method),
                                prices[i],
                                i in due,
                                m["us"][2],
                                view["stamp"],
                                m["deadline"],
                            )
                        )
                    if trial is self.immediate:
                        self.assertEqual(results.count("false"), 7)
                        self.assertEqual(results.count("hit"), 0)
                        self.assertEqual(sum(results[i] == "absent" for i in due), 8)
                    else:
                        self.assertEqual(results[:20].count("hit"), 8)
                        self.assertEqual(results[20:].count("hit"), 5)
                        self.assertEqual(results.count("false"), 0)
                    self.assertEqual(results.count("late"), 0)
