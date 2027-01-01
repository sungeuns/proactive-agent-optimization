"""Replay the corrected layout and compare each watch with the original run."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "results/measured/gauge-edges.json"
NEW = ROOT / "results/measured/gauge-fit.json"
OLD_PIN = "b1ca749453a1aa25b60aba7bd429d38d12b64002385d2d8cfb6ac14ad191b887"
PIN = "9abebd228bc8beefbbaec0a15956964eb231e2231c274d952d76a4896d73119e"
SOURCES = (
    "research/gauge-edges-plan.ko.md",
    "results/measured/gauge-screen.json",
    "optional/gauge_edges.cjs",
    "research/gauge-fit-plan.ko.md",
    "results/measured/gauge-edges.json",
    "optional/gauge_fit.cjs",
    "tools/gauge_caps.cjs",
    "tools/rung.js",
    "tools/stamp.js",
)
LIMITS = (9999, 10000, 10001)
ARMS = {
    f"{method}{limit}": (method, limit)
    for limit in LIMITS
    for method in ("rounded", "paired", "bands")
}
PRODUCTS = {f"X{i:02}": 9700 + i for i in range(48)}
CARDS = {
    f"{arm}.{sku}": (arm, sku)
    for arm, (_, limit) in ARMS.items()
    for sku, price in PRODUCTS.items()
    if price + 301 > limit
}
POSITION = {name: i for i, name in enumerate(CARDS)}
WINDOW = 2400


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate key")
    return data


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def certifiable(arm, amount):
    # Solve for the largest published breakpoint below the registered limit.
    mode, limit = ARMS[arm]
    if mode == "bands":
        edges = LIMITS
    elif mode == "paired":
        edges = (9499, 9500, 9999, 10000, 10499, 10500)
    else:
        edges = (9500, 10000, 10500)
    return amount <= max(edge for edge in edges if edge <= limit)


class GaugeFit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = json.loads(OLD.read_bytes(), object_pairs_hook=unique)
        cls.new = json.loads(NEW.read_bytes(), object_pairs_hook=unique)

    def pairs(self):
        return zip(self.old["shops"], self.new["shops"], strict=True)

    def test_evidence_layout_and_unchanged_store_inputs(self):
        self.assertEqual(digest(OLD), OLD_PIN)
        self.assertEqual(digest(NEW), PIN)
        self.assertEqual(
            self.new["sources"],
            {Path(file).name: digest(ROOT / file) for file in SOURCES},
        )
        self.assertEqual(len(CARDS), 429)
        self.assertEqual(sum(i % 18 >= 14 for i in POSITION.values()), 93)
        self.assertEqual(len(self.new["shops"]), 2)
        for j, (before, after) in enumerate(self.pairs()):
            self.assertIs(after["swap"], bool(j))
            self.assertEqual(after["orders"], 0)
            self.assertEqual(after["browser"], before["browser"])
            self.assertEqual(after["versions"], before["versions"])
            self.assertEqual(len(after["cases"]), 12)
            for old, case in zip(before["cases"], after["cases"], strict=True):
                self.assertNotIn("layout", old["response"])
                self.assertEqual(
                    case["response"]["layout"],
                    {"width": 2048, "height": 1600, "cards": 429, "outside": 0},
                )
                self.assertEqual(case["scene"], old["scene"])
                self.assertEqual(case["truth"], old["truth"])
                self.assertEqual(list(case["truth"]), list(PRODUCTS))
                for sku, (delivery, fee, amount) in case["truth"].items():
                    self.assertEqual(amount, PRODUCTS[sku] + delivery + fee)
                for field in ("bytes", "want"):
                    self.assertEqual(case["requests"][field], old["requests"][field])

    def test_only_first_certifiable_turn_spends_each_registration(self):
        costs = Counter()
        for before, after in self.pairs():
            spent = set()
            for old, case in zip(before["cases"], after["cases"], strict=True):
                expected = {arm: [] for arm in ARMS}
                for key, (arm, sku) in CARDS.items():
                    amount = old["truth"][sku][2]
                    if key not in spent and certifiable(arm, amount):
                        expected[arm].append(sku)
                        spent.add(key)
                self.assertEqual(tuple(case["requests"]["want"]), tuple(ARMS))
                self.assertEqual(case["requests"]["want"], expected)
                self.assertEqual(set(case["checked"]), {a for a in ARMS if expected[a]})
                for arm, (_, _, rows) in case["checked"].items():
                    self.assertEqual(list(rows), expected[arm])
                    self.assertEqual(rows, old["checked"][arm][2])
                    for sku, quote in rows.items():
                        self.assertEqual(quote, old["truth"][sku])
                        self.assertLessEqual(quote[2], ARMS[arm][1])
                        costs[arm] += 1
            self.assertEqual(len(spent), 381)
            self.assertEqual(
                CARDS.keys() - spent, {f"rounded9999.{s}" for s in PRODUCTS}
            )
        self.assertEqual([costs[a] for a in ARMS], [0, 96, 96, 96, 96, 96, 94, 94, 94])

    def test_quote_arrival_write_and_frame_order_under_both_deadlines(self):
        previous = self.old["shops"][-1]["cases"][-1]["requests"]["start"] + WINDOW
        delays, spans = [], []
        for shop in self.new["shops"]:
            for case in shop["cases"]:
                req, reply = case["requests"], case["response"]
                screen = reply["screen"]
                issued, start = req["at"], req["start"]
                self.assertTrue(previous < issued <= start)
                previous = start + screen["last"]
                self.assertTrue(0 <= screen["first"] < screen["cleared"])
                self.assertTrue(WINDOW - 60 <= screen["cleared"] < WINDOW)
                self.assertLess(start + screen["cleared"], issued + WINDOW)
                self.assertGreaterEqual(screen["last"], WINDOW + 120)
                self.assertEqual((screen["remaining"], screen["late"]), (0, 0))
                self.assertTrue(0 < screen["maxGap"] < 500)
                self.assertLessEqual(
                    screen["last"], screen["frames"] * screen["maxGap"]
                )

                # Completion order can vary between studies. Within a run,
                # all writes follow the batch receipt and its SKU order.
                arrivals = reply["arrivals"]
                self.assertEqual([a for a, _, _ in arrivals], list(case["checked"]))
                receipt = {}
                prior = start
                for arm, arrived, count in arrivals:
                    opened, closed, rows = case["checked"][arm]
                    self.assertTrue(
                        start <= opened < closed <= arrived < issued + WINDOW
                    )
                    self.assertLessEqual(prior, arrived)
                    prior = arrived
                    self.assertEqual(count, len(rows))
                    delays.append(arrived - issued)
                    for sku, (_, _, amount) in rows.items():
                        receipt[f"{arm}.{sku}"] = (arrived, f"{amount:,}원")
                writes = screen["writes"]
                self.assertEqual([label for label, _, _ in writes], list(receipt))
                written = {}
                last_write = 0
                for label, value, t in writes:
                    arrival, price = receipt[label]
                    self.assertEqual(value, price)
                    self.assertLessEqual(arrival, start + t)
                    self.assertTrue(last_write <= t < WINDOW - 60)
                    last_write = written[label] = t

                runs = screen["runs"]
                order = [(t, POSITION[key]) for key, _, t, _, _ in runs]
                self.assertEqual(order, sorted(order))
                self.assertCountEqual([r[0] for r in runs], list(written))
                for key, amount, t, end, frames in runs:
                    self.assertEqual(amount, receipt[key][1])
                    self.assertTrue(written[key] <= t <= end <= screen["cleared"])
                    self.assertTrue(screen["first"] <= t <= end < WINDOW)
                    self.assertLess(start + end, issued + WINDOW)
                    self.assertTrue(1 < frames <= screen["frames"])
                    self.assertLessEqual(end - t, (frames - 1) * screen["maxGap"])
                    self.assertGreaterEqual(end - t, 500)
                    spans.append(end - t)
        self.assertEqual((len(delays), len(spans)), (60, 762))
        self.assertEqual((max(delays), min(spans), max(spans)), (695, 1617, 2094))

    def test_paired_recovery_and_first_eligible_displays(self):
        first, later, restored = Counter(), Counter(), Counter()
        restored_first = 0
        for before, after in self.pairs():
            eligible = set()
            shown = set()
            for old, case in zip(before["cases"], after["cases"], strict=True):
                a, b = old["response"]["screen"], case["response"]["screen"]
                self.assertCountEqual(
                    [w[:2] for w in a["writes"]], [w[:2] for w in b["writes"]]
                )
                prior = {(k, v) for k, v, t, e, _ in a["runs"] if e - t >= 500}
                live = {(k, v) for k, v, t, e, _ in b["runs"] if e - t >= 500}
                self.assertLessEqual(prior, live)
                self.assertEqual(
                    live - prior, {(k, v) for k, v in live if POSITION[k] % 18 >= 14}
                )
                for key, value in live:
                    arm, sku = CARDS[key]
                    amount = old["truth"][sku][2]
                    self.assertEqual(value, f"{amount:,}원")
                    self.assertLessEqual(amount, ARMS[arm][1])
                    self.assertNotIn(key, shown)
                    shown.add(key)
                    bucket = later if key in eligible else first
                    bucket[arm] += 1
                    if (key, value) not in prior:
                        restored[arm] += 1
                        restored_first += key not in eligible
                eligible.update(
                    k for k, (a, s) in CARDS.items() if old["truth"][s][2] <= ARMS[a][1]
                )
            self.assertEqual(eligible, set(CARDS))
            self.assertEqual(len(shown), 381)
        self.assertEqual([first[a] for a in ARMS], [0, 96, 96, 96, 96, 96, 89, 89, 94])
        self.assertEqual(later, {"rounded10001": 5, "paired10001": 5})
        self.assertEqual(
            [restored[a] for a in ARMS], [0, 24, 24, 16, 24, 24, 16, 24, 18]
        )
        self.assertEqual([c.total() for c in (first, later, restored)], [752, 10, 170])
        self.assertEqual(restored_first, 169)
