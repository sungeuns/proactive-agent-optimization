"""Offline evidence checks for the three public thresholds and two Rung controls."""

import json
import unittest
from bisect import bisect_left
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "results/measured/gauge-screen.json"
RESULT = ROOT / "results/measured/gauge-edges.json"
REFERENCE_PIN = "e304a993ddb200b6b88ec7b30559833af1324d44b658bed8e91c5fa41d12d9ff"
PIN = "b1ca749453a1aa25b60aba7bd429d38d12b64002385d2d8cfb6ac14ad191b887"
SOURCES = (
    "research/gauge-edges-plan.ko.md",
    "results/measured/gauge-screen.json",
    "optional/gauge_edges.cjs",
    "tools/gauge_caps.cjs",
    "tools/rung.js",
    "tools/stamp.js",
)
SKUS = tuple(f"X{i:02}" for i in range(48))
LIMITS = (9999, 10000, 10001)
METHODS = ("rounded", "paired", "bands")
ARMS = {f"{m}{b}": (m, b) for b in LIMITS for m in METHODS}
WINDOW = 2400


def unique(fields):
    obj = dict(fields)
    if len(obj) != len(fields):
        raise ValueError("Duplicate key")
    return obj


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def unit(sku):
    return 9700 + int(sku[1:])


def schedule(cases):
    # Independently solve for the maximum total each scheme can certify
    # at each budget. The fixtures range from 9941 to 10049 won.
    cutoffs = {
        "rounded": (9500, 10000, 10000),
        "paired": (9999, 10000, 10000),
        "bands": LIMITS,
    }
    first, requested = {}, {}
    for arm, (mode, budget) in ARMS.items():
        threshold = cutoffs[mode][LIMITS.index(budget)]
        for sku in SKUS:
            if unit(sku) + 301 <= budget:
                continue
            totals = [c["truth"][sku][2] for c in cases]
            key = arm + "." + sku
            first[key] = next(t for t, price in enumerate(totals) if price <= budget)
            for t, price in enumerate(totals):
                if price <= threshold:
                    requested[key] = t
                    break
    return first, requested


def body_sizes(shop_index, rev, at, truth):
    def size(value):
        return len(json.dumps(value, separators=(",", ":")).encode("utf-8"))

    store = ("one", "two")[shop_index]
    market = [store, "sale", "KRW", "region"]
    scope = [store, "sale", "region"]
    sizes = []
    for kind, steps in (("T", [10000, 10500]), ("B", [9999, 10000, 10499])):
        rows = [[s, unit(s), next(n for n in steps if n >= truth[s][2])] for s in SKUS]
        # Rung includes unit and a 13-digit grant expiry. The exact grant
        # epoch isn't recorded and doesn't affect its serialized width.
        sizes.append(size(["rung-1", kind, market, rev, at, at + 600000, rows, 500]))
    labels = [[s, bisect_left(LIMITS, truth[s][2])] for s in SKUS]
    sizes.append(size(["gauge-krw-1", scope, LIMITS, rev, at, at + WINDOW, labels]))
    return sizes


class GaugeEdges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(RESULT.read_bytes(), object_pairs_hook=unique)
        cls.shops = cls.data["shops"]
        cls.ref = json.loads(REFERENCE.read_bytes(), object_pairs_hook=unique)["shops"]

    def test_two_rebuilt_stores_and_publication_inputs(self):
        self.assertEqual(digest(RESULT), PIN)
        self.assertEqual(digest(REFERENCE), REFERENCE_PIN)
        self.assertEqual(
            self.data["sources"],
            {Path(f).name: digest(ROOT / f) for f in SOURCES},
        )
        self.assertEqual(len(self.shops), 2)
        totals = Counter()
        for j, shop in enumerate(self.shops):
            self.assertIs(shop["swap"], bool(j))
            self.assertEqual(shop["versions"], self.ref[j]["versions"])
            self.assertEqual(shop["browser"], self.ref[j]["browser"])
            self.assertEqual(shop["orders"], 0)
            self.assertEqual(len(shop["cases"]), 12)
            for t, case in enumerate(shop["cases"]):
                original = self.ref[j]["cases"][t]
                self.assertEqual(case["scene"], original["scene"])
                truth = case["truth"]
                self.assertEqual(tuple(truth), SKUS)
                self.assertEqual(truth, original["truth"])
                for sku, (delivery, fees, total) in truth.items():
                    self.assertEqual(unit(sku) + delivery + fees, total)
                    totals[total] += 1
                request = case["requests"]
                self.assertEqual(
                    request["bytes"], body_sizes(j, t + 1, request["at"], truth)
                )
        self.assertEqual(
            (totals.total(), min(totals), max(totals)), (1152, 9941, 10049)
        )
        # The two singleton bands expose exact delivered amounts.
        self.assertEqual((totals[10000], totals[10001]), (7, 22))

    def test_per_registration_queue_budget_and_full_cart_results(self):
        calls = Counter()
        # The paid volume counts cart rows. One process serves an entire
        # nonempty method/budget group, so it is not a per-cart stopwatch.
        by_turn = [
            (0, 4, 232, 32, 0, 9, 104, 0, 0, 0, 0, 0),
            (96, 0, 0, 0, 118, 167, 0, 0, 0, 0, 0, 0),
        ]
        for j, shop in enumerate(self.shops):
            first, selected = schedule(self.ref[j]["cases"])
            self.assertEqual((len(first), len(selected)), (429, 381))
            used = set()
            for t, case in enumerate(shop["cases"]):
                want = case["requests"]["want"]
                self.assertEqual(tuple(want), tuple(ARMS))
                self.assertEqual(sum(map(len, want.values())), by_turn[j][t])
                for arm in ARMS:
                    expected = [
                        sku for sku in SKUS if selected.get(f"{arm}.{sku}") == t
                    ]
                    self.assertEqual(want[arm], expected)
                self.assertEqual(set(case["checked"]), {a for a in ARMS if want[a]})
                for arm, (_, _, rows) in case["checked"].items():
                    self.assertEqual(list(rows), want[arm])
                    budget = ARMS[arm][1]
                    for sku, row in rows.items():
                        label = arm + "." + sku
                        self.assertNotIn(label, used)
                        used.add(label)
                        self.assertGreater(unit(sku) + 301, budget)
                        self.assertEqual(row, case["truth"][sku])
                        self.assertLessEqual(row[2], budget)
                        self.assertGreaterEqual(t, first[label])
                        calls[arm] += 1
            self.assertEqual(used, set(selected))
            self.assertEqual(sum(len(c["checked"]) for c in shop["cases"]), (36, 24)[j])
        self.assertEqual([calls[a] for a in ARMS], [0, 96, 96, 96, 96, 96, 94, 94, 94])

    def test_batches_finish_before_receiver_writes_and_expiry(self):
        previous = 0
        writes_total = 0
        delays = []
        spans = []
        for shop in self.shops:
            labels = list(schedule(shop["cases"])[0])
            for case in shop["cases"]:
                req, response = case["requests"], case["response"]
                screen = response["screen"]
                at, start = req["at"], req["start"]
                self.assertTrue(previous < at <= start)
                previous = start + screen["last"]
                self.assertGreaterEqual(screen["last"], WINDOW + 120)
                self.assertTrue(0 <= screen["first"] < screen["cleared"])
                self.assertTrue(WINDOW - 60 <= screen["cleared"] < WINDOW)
                self.assertLess(start + screen["cleared"], at + WINDOW)
                self.assertEqual((screen["late"], screen["remaining"]), (0, 0))
                self.assertTrue(0 < screen["maxGap"] < 500)
                self.assertLessEqual(
                    screen["last"], screen["frames"] * screen["maxGap"]
                )

                arrivals = response["arrivals"]
                self.assertEqual([a for a, _, _ in arrivals], list(case["checked"]))
                last = start
                approved = {}
                for arm, arrived, count in arrivals:
                    opened, closed, rows = case["checked"][arm]
                    self.assertTrue(start <= opened < closed <= arrived < at + WINDOW)
                    self.assertLessEqual(last, arrived)
                    delays.append(arrived - at)
                    last = arrived
                    self.assertEqual(count, len(rows))
                    for sku, (_, _, total) in rows.items():
                        approved[arm + "." + sku] = (f"{total:,}원", arrived)
                writes = {}
                for label, amount, t in screen["writes"]:
                    self.assertNotIn(label, writes)
                    price, arrival = approved[label]
                    self.assertEqual(amount, price)
                    self.assertLessEqual(arrival, start + t)
                    self.assertLess(t, WINDOW - 60)
                    writes[label] = t
                self.assertEqual(set(writes), set(approved))
                writes_total += len(writes)
                runs = set()
                for label, value, t, end, frames in screen["runs"]:
                    self.assertNotIn(label, runs)
                    runs.add(label)
                    self.assertEqual(value, approved[label][0])
                    self.assertTrue(screen["first"] <= t <= end <= screen["cleared"])
                    self.assertLessEqual(writes[label], t)
                    self.assertTrue(1 < frames <= screen["frames"])
                    self.assertLessEqual(end - t, (frames - 1) * screen["maxGap"])
                    self.assertLess(start + end, at + WINDOW)
                    spans.append(end - t)
                # Source CSS has 18 columns. Both stores lost the same four
                # rightmost columns to the visibility check despite DOM writes.
                self.assertEqual(runs, {k for k in writes if labels.index(k) % 18 < 14})
        self.assertEqual((len(delays), max(delays)), (60, 703))
        self.assertEqual(writes_total, 762)
        self.assertEqual((len(spans), min(spans), max(spans)), (592, 1616, 2098))

    def test_first_and_later_displays_at_least_500_ms(self):
        hits, later, unseen, unqueried = Counter(), Counter(), Counter(), Counter()
        for j, shop in enumerate(self.shops):
            first, selected = schedule(self.ref[j]["cases"])
            shown = set()
            for t, case in enumerate(shop["cases"]):
                for label, value, begin, end, _ in case["response"]["screen"]["runs"]:
                    self.assertNotIn(label, shown)
                    arm, sku = label.split(".")
                    self.assertEqual(value, f"{case['truth'][sku][2]:,}원")
                    self.assertGreaterEqual(end - begin, 500)
                    self.assertEqual(selected[label], t)
                    shown.add(label)
                    bucket = hits if t == first[label] else later
                    bucket[arm] += 1
            self.assertEqual(len(shown), 296)
            unseen.update(label.split(".")[0] for label in selected.keys() - shown)
            unqueried.update(
                label.split(".")[0] for label in first.keys() - selected.keys()
            )
        self.assertEqual([hits[a] for a in ARMS], [0, 72, 72, 80, 72, 72, 73, 66, 76])
        self.assertEqual(later, {"rounded10001": 5, "paired10001": 4})
        self.assertEqual([unseen[a] for a in ARMS], [0, 24, 24, 16, 24, 24, 16, 24, 18])
        self.assertEqual(unqueried, {"rounded9999": 96})
        self.assertEqual(
            [c.total() for c in (hits, later, unseen, unqueried)], [583, 9, 170, 96]
        )
