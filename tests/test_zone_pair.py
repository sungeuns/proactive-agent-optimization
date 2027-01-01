"""Reconstruct the two-candidate trial from the captured seller and browser records."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from statistics import median

from tests.test_zone import NORMAL, ORDER, PRICES, ROOT, row, valid, view

PIN = "b23baebad2bab6328f45b17b55abd628389db17df8b9be19fe6d36919318fb3e"
DURATION = 1500
CASES = {
    "three": (3000, 3000),
    "four": (4000, 4000),
    "five": (5000, 5000),
    "six": (6000, 6000),
    "down": (6000, 3000),
    "up": (3000, 6000),
    "middle": (6000, 4000),
    "inside": (6001, 5000),
}
# Per method: private calls, single-item carts, top matches, lower matches, misses.
EXPECTED = {
    "serial": (28, 28, 8, 8, 0),
    "priceTwo": (16, 32, 8, 8, 0),
    "areaOne": (14, 14, 8, 4, 4),
    "areaTwo": (16, 32, 12, 4, 0),
    "all": (16, 80, 16, 0, 0),
}


def policy(price):
    return {
        "default": {"fee": 3000, "threshold": 100000},
        "63122": {"fee": price, "threshold": 100000},
    }


def docs(price, at, end):
    items = [[sku, str(n)] for sku, n in PRICES.items()]
    rates = [["63122", price, 100000], ["default", 3000, 100000]]
    lines = [
        f"zone-1 shop KR KRW winter step 1 at {at} before {end}",
        "SKU Unit",
        *[" ".join(entry) for entry in items],
    ]

    def html(rows):
        tail = ["Postcode Fee FreeFrom", *[" ".join(map(str, r)) for r in rows]]
        return "<pre>" + "<br>".join(lines + (tail if rows else [])) + "</pre>"

    doc = ["zone-1", ["shop", "KR", "KRW", "winter"], 1, at, end, items, rates]
    return {
        "price": html([]),
        "flat": html(rates[1:]),
        "html": html(rates),
        "json": json.dumps(doc, separators=(",", ":")),
    }


def batches(name, method):
    first, final = CASES[name]
    top = ORDER[0]
    cheap = min(ORDER[1:], key=PRICES.get)
    if method == "serial":
        return [[top]] if valid(row(top, policy(final)["63122"])) else [[top], [cheap]]
    if method == "priceTwo":
        return [[top, cheap]]
    if method == "all":
        return [list(ORDER)]
    projected = [s for s in ORDER if valid(row(s, policy(first)["63122"]))]
    if method == "areaOne":
        return [projected[:1]] if projected else []
    if method == "areaTwo":
        return [[top, projected[0] if projected and projected[0] != top else cheap]]
    raise ValueError(method)


def span(samples):
    return min(samples), median(samples), max(samples)


class ZonePair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "results/measured/zone-pair.json").read_bytes()
        cls.digest = sha256(raw).hexdigest()
        cls.data = json.loads(raw)

    def cases(self):
        for i, shop in enumerate(self.data["stores"]):
            for name, c in shop["cases"].items():
                yield i, name, c

    def trials(self):
        for i, name, c in self.cases():
            for r in c["screens"]:
                yield i, name, c, r

    def test_pinned_protocol_and_counterbalanced_order(self):
        self.assertEqual(self.digest, PIN)
        plan = (ROOT / "research/zone-pair-plan.ko.md").read_bytes()
        self.assertEqual(self.data["plan"], sha256(plan).hexdigest())
        first, second = self.data["stores"]
        self.assertEqual(first["browser"], second["browser"])
        self.assertEqual(first["versions"], second["versions"])
        self.assertEqual(first["versions"]["wordpress"], "7.2")
        self.assertEqual(first["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(first["versions"]["timezone"], "Asia/Seoul")
        for i, shop in enumerate((first, second)):
            self.assertEqual(shop["orders"], 0)
            self.assertIs(shop["reverse"], bool(i))
            self.assertEqual(
                list(shop["cases"]), list(CASES)[::-1] if i else list(CASES)
            )
        prev = 0
        for i, _, c in self.cases():
            self.assertTrue(prev < c["registered"] < c["ready"] < c["at"] - 400)
            self.assertEqual(c["end"], (c["registered"] // 1000 + 6) * 1000)
            self.assertEqual(c["end"] - c["at"], DURATION)
            prev = c["end"]
            methods = [r["id"] for r in c["screens"]]
            self.assertEqual(methods, list(EXPECTED)[::-1] if i else list(EXPECTED))

    def test_store_publication_and_final_reference_carts(self):
        for i, name, c in self.cases():
            with self.subTest(store=i, name=name):
                first, last = CASES[name]
                for k in ("initial", "live"):
                    self.assertEqual(
                        c[k], {"products": view(k == "live"), "zones": policy(first)}
                    )
                self.assertEqual(c["current"], policy(last))
                self.assertEqual(
                    c["truth"], [row(s, policy(last)["63122"]) for s in PRICES]
                )
                self.assertEqual(c["after"], NORMAL)
                self.assertEqual(c["docs"], docs(first, c["at"], c["end"]))
                self.assertCountEqual(c["paths"], ["/price"] * 3 + ["/json"] * 2)
                self.assertCountEqual(
                    c["carts"],
                    [
                        f"{m}-{j}"
                        for m in EXPECTED
                        for j, _ in enumerate(batches(name, m))
                    ],
                )

    def test_independent_saves_calls_and_cart_lines(self):
        for i, name, c, r in self.trials():
            method = r["id"]
            with self.subTest(store=i, case=name, method=method):
                wanted = batches(name, method)
                self.assertEqual([q["items"] for q in r["checks"]], wanted)
                self.assertEqual(len(r["records"]), max(1, len(wanted)))
                previous = r["received"]
                self.assertTrue(c["at"] <= previous < c["end"] - 50)
                for j, (saved, state) in enumerate(r["records"]):
                    count = len(wanted[j]) if wanted else 0
                    now = state[2]
                    self.assertEqual(state, [1, c["end"], now, count, bool(count)])
                    self.assertIs(state[-1], bool(count))
                    self.assertTrue(previous <= now <= saved < c["end"] - 50)
                    if not count:
                        continue
                    q = r["checks"][j]
                    start, finish, rows = c["carts"][f"{method}-{j}"]
                    self.assertTrue(
                        saved <= q["at"] <= start < finish <= q["finished"] < c["end"]
                    )
                    self.assertLess(q["at"], c["end"] - 50)
                    self.assertEqual(
                        rows,
                        [row(s, policy(CASES[name][1])["63122"]) for s in wanted[j]],
                    )
                    previous = q["finished"]

    def test_first_eligible_checked_item_and_exact_amount(self):
        for i, name, c, r in self.trials():
            method = r["id"]
            with self.subTest(store=i, case=name, method=method):
                s = r["screen"]
                gap = s["maxGap"]
                self.assertTrue(0 <= s["first"] <= gap)
                self.assertTrue(DURATION + 120 <= s["last"] <= s["frames"] * gap)
                self.assertTrue(DURATION - 60 <= s["cleared"] < DURATION)
                self.assertEqual((s["late"], s["remaining"]), (0, 0))
                rows = [
                    line
                    for j in range(len(r["checks"]))
                    for line in c["carts"][f"{method}-{j}"][2]
                ]
                good = [entry for entry in rows if valid(entry)]
                n = r["display"]
                if not good:
                    self.assertEqual((n, s["writes"], s["runs"]), (None, [], []))
                    continue
                sku, price, total, fee = good[0]
                self.assertEqual(
                    n,
                    {
                        "item": sku,
                        "price": price,
                        "total": total,
                        "shipping": fee,
                        "step": 1,
                        "before": c["end"],
                        "at": n["at"],
                        "localId": "my-other" if len(r["checks"]) > 1 else "my-one",
                    },
                )
                [(item, text, stamp)] = s["writes"]
                [(seen, value, a, b, frames)] = s["runs"]
                self.assertEqual((item, text), (sku, f"{int(total):,}원"))
                self.assertEqual((seen, value), (item, text))
                self.assertTrue(
                    r["checks"][-1]["finished"]
                    <= n["at"]
                    <= c["at"] + stamp
                    < c["end"] - 60
                )
                self.assertTrue(stamp <= a <= b <= s["cleared"])
                self.assertTrue(1 <= frames <= s["frames"])
                self.assertLessEqual(a - stamp, gap + 1)
                self.assertLessEqual(s["cleared"] - b, gap + 1)
                self.assertLessEqual(b - a, (frames - 1) * gap)

    def test_calls_vs_unit_cost_and_preferred_match(self):
        totals = {k: Counter() for k in EXPECTED}
        for _, _, c, r in self.trials():
            by_id = {entry[0]: entry for entry in c["truth"]}
            top = next(s for s in ORDER if valid(by_id[s]))
            count = totals[r["id"]]
            count["calls"] += len(r["checks"])
            count["units"] += sum(len(q["items"]) for q in r["checks"])
            matches = [
                sku
                for sku, _, a, b, frames in r["screen"]["runs"]
                if frames and 0 <= a <= b < DURATION and b - a >= 200
            ]
            self.assertLessEqual(len(matches), 1)
            count[
                "missing" if not matches else "top" if matches[0] == top else "lower"
            ] += 1
        for method, count in totals.items():
            self.assertEqual(
                tuple(count[k] for k in ("calls", "units", "top", "lower", "missing")),
                EXPECTED[method],
            )

    def test_last_response_first_frame_and_observed_duration(self):
        # Per method, ms since release for the final quote and first visible
        # frame, then the span between that frame and the last visible frame.
        expected = {
            "serial": ((252, 486, 535), (260, 495.5, 547), (882, 933.5, 1167)),
            "priceTwo": ((252, 290.5, 342), (261, 296.5, 354), (1077, 1133, 1167)),
            "areaOne": ((236, 283.5, 326), (259, 296, 340), (1091, 1134, 1167)),
            "areaTwo": ((262, 297.5, 359), (276, 312, 374), (1054, 1117, 1151)),
            "all": ((295, 335.5, 384), (310, 343.5, 396), (1034, 1084, 1117)),
        }
        for method in EXPECTED:
            final, first, duration = [], [], []
            for _, _, c, r in self.trials():
                if r["id"] != method:
                    continue
                if r["checks"]:
                    final.append(r["checks"][-1]["finished"] - c["at"])
                for _, _, a, b, _ in r["screen"]["runs"]:
                    first.append(a)
                    duration.append(b - a)
            self.assertEqual(
                (span(final), span(first), span(duration)),
                expected[method],
            )

    def test_sensitivity_to_longer_exposure(self):
        # Exploratory only. The plan fixes 200 ms as the primary endpoint.
        for threshold in (0, 500, 750, 1000):
            seen, top = Counter(), Counter()
            for _, _, c, r in self.trials():
                by_id = {entry[0]: entry for entry in c["truth"]}
                choice = next(s for s in ORDER if valid(by_id[s]))
                for sku, _, a, b, _ in r["screen"]["runs"]:
                    if b - a >= threshold:
                        seen[r["id"]] += 1
                        top[r["id"]] += int(sku == choice)
            for method, (_, _, best, lower, _) in EXPECTED.items():
                expected = (best + lower, best)
                if method == "serial" and threshold == 1000:
                    expected = (4, 4)
                self.assertEqual((seen[method], top[method]), expected)
