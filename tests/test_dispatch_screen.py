"""Reconstruct the 30 original public documents, private calls and screen counts."""

import hashlib
import json
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results/measured/dispatch-screen.json"
PLAN = ROOT / "research/dispatch-screen-plan.ko.md"
PIN = "1c8c2295a1063ee25e6f082339240c972eef424eeb45bc6687e303f604f417af"
MODES = ("unit", "html", "direct", "chunk", "shared")
WINDOWS = ((8, 8, 1500), (2000, 512, 1000), (2000, 512, 3000))
BUDGET = 10000


def unique(pairs):
    if len(pairs) != len(dict(pairs)):
        raise ValueError("Repeated key in log")
    return dict(pairs)


def catalog(swapped, phase):
    # Order X34 through X41. The second store moves each role to a new SKU.
    roles = (
        ("paid", "never", "flash", "late", "deep", "restock", "gain", "price")
        if swapped
        else ("gain", "price", "late", "flash", "restock", "deep", "paid", "never")
    )
    fixed = {"late": 9701, "flash": 9725, "deep": 9750, "never": 9999}
    items = []
    for i, role in enumerate(roles, 34):
        price = fixed.get(role, 9700) - int(role == "price" and phase == 2)
        absent = role == "restock" and phase == 1
        amounts = [None, None] if absent else [str(price), "11000"]
        items.append([f"X{i}", *amounts, role in ("gain", "flash", "late", "restock")])
    return {
        "items": items,
        "zones": {"63122": [301, 301 - phase, 20000], "default": [301, 301, 20000]},
    }


def amounts(case):
    sample = case["sample"][2]
    standard, reduced, threshold = sample["zones"]["63122"]
    rows = {}
    for item, raw, _, member in sample["items"]:
        unit = int(raw)
        fee = 0 if unit >= threshold else reduced if member else standard
        rows[item] = (unit, fee)
    for i in range(case["width"] - len(rows)):
        rows[f"S{i}"] = (9700 if case.get("dense") else 13000 + i, 301)
    return rows


def publication(case):
    """Rebuild from the seller's data, including the full unqueried tail."""
    mode = case["mode"]
    at = case["sample"][0]
    end = case["until"]
    rows = []
    for sku, (unit, fee) in amounts(case).items():
        row = [sku, unit]
        if mode != "unit":
            row.append(((unit + fee + 499) // 500) * 500)
        rows.append(row)
    if mode in ("unit", "html"):
        head = f"stamp-1 P shop day KRW special 1 {at} {end}"
        title = "Item Price"
        if mode == "html":
            head = f"rung-1 T shop day KRW special 1 {at} {end} 500"
            title += " DeliveredUpper"
        lines = [" ".join(map(str, row)) for row in rows]
        return "<pre>" + "<br>".join([head, title, *lines]) + "</pre>"
    if mode not in ("direct", "chunk", "shared", "unitFirst", "upperFirst"):
        raise ValueError("Unknown publication mode")
    doc = ["rung-1", "T", ["shop", "day", "KRW", "special"], 1, at, end, rows, 500]
    return json.dumps(doc, separators=(",", ":"))


def queue(case, order):
    # Zero-based positions specified by the evenly spaced placement.
    locations = (0, 2, 5, 7) if case["n"] == 8 else (0, 170, 341, 511)
    targets = dict(zip(locations, order, strict=True))
    rest = iter(sku for sku in amounts(case) if sku not in order)
    return [targets[i] if i in targets else next(rest) for i in range(case["n"])]


class DispatchScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = RAW.read_bytes()
        cls.data = json.loads(cls.raw, object_pairs_hook=unique)
        cls.stores = cls.data["stores"]
        cls.cases = [c for shop in cls.stores for c in shop["cases"]]

    def ordered(self, *values):
        self.assertTrue(all(type(v) is int for v in values))
        self.assertEqual(list(values), sorted(values))

    def test_plan_fresh_samples_per_condition_and_reversed_order(self):
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), PIN)
        self.assertEqual(
            hashlib.sha256(PLAN.read_bytes()).hexdigest(), self.data["plan"]
        )
        self.assertEqual([shop["swap"] for shop in self.stores], [False, True])
        modes = [(m, *window) for window in WINDOWS for m in MODES]
        prior = 0
        for shop in self.stores:
            swapped = shop["swap"]
            self.assertEqual(shop["orders"], 0)
            self.assertEqual(shop["versions"]["woocommerce"], "11.4.1")
            self.assertEqual(
                shop["browser"],
                {"chromium": "151.0.7922.34", "node": "v24.19.0", "sqlite": "3.53.3"},
            )
            ids = (
                ("X39", "X37", "X41", "X40")
                if swapped
                else ("X34", "X35", "X36", "X38")
            )
            self.assertEqual(shop["order"], list(ids))
            self.assertEqual(len(shop["before"]), 3)
            for phase, (a, b, observed) in enumerate(shop["before"]):
                self.assertEqual(observed, catalog(swapped, phase))
                self.ordered(prior, a, b)
                prior = b + 1
            self.assertEqual(
                [(c["mode"], c["width"], c["n"], c["duration"]) for c in shop["cases"]],
                modes[::-1] if swapped else modes,
            )
            for c in shop["cases"]:
                a, b, snapshot = c["sample"]
                self.assertEqual(snapshot, catalog(swapped, 2))
                self.ordered(prior, a, b, c["built"], c["start"] - 1)
                self.ordered(c["start"], c["begin"], c["start"] + 1, c["finish"])
                self.assertEqual(c["until"] - c["start"], c["duration"])
                self.assertLess(c["until"] - a, 60000)
                self.assertLess(c["until"] - shop["before"][0][0] + 1000, 86400000)
                prior = max(c["finish"], c["start"] + c["screen"]["last"])

    def test_bytes_full_validation_and_four_eligible_locations(self):
        lengths = {}
        for shop in self.stores:
            for c in shop["cases"]:
                stream = publication(c).encode("ascii")
                self.assertEqual(
                    (len(stream), hashlib.sha256(stream).hexdigest()),
                    (c["bytes"], c["sha256"]),
                )
                lengths[c["width"], c["mode"]] = len(stream)
                rows = amounts(c)
                self.assertEqual(len(rows), c["width"])
                self.assertEqual(
                    [sum(rows[i]) for i in shop["order"]], [9999, 10000, 10000, 9999]
                )
                self.assertEqual(
                    {i for i, v in rows.items() if sum(v) <= BUDGET}, set(shop["order"])
                )
                items = queue(c, shop["order"])
                self.assertEqual(len(set(items)), c["n"])
                self.assertEqual(
                    [i for i, k in enumerate(items) if sum(rows[k]) <= BUDGET],
                    [0, 2, 5, 7] if c["n"] == 8 else [0, 170, 341, 511],
                )
                self.assertEqual(sum(rows[k][0] <= BUDGET for k in items), 8)
        self.assertEqual(
            [[lengths[n, m] for m in MODES] for n in (8, 2000)],
            [[181, 247, 233, 233, 233], [28951, 40969, 42947, 42947, 42947]],
        )

    def verify_carts(self, c, order):
        rows = amounts(c)
        end = c["until"]
        carts = c["carts"]
        events = c["events"]
        # The number of first writes includes synthetic rows whose timestamps
        # are not retained. Only second writes can follow a non-synthetic quote.
        second = sum(len(seq) >= 3 for seq in events.values())
        first_writes = c["writes"] - second
        self.assertTrue(0 <= first_writes <= c["n"])
        prefix = queue(c, order)[:first_writes]
        self.assertEqual(list(events), [k for k in prefix if k.startswith("X")])
        eligible = {k for k in prefix if sum(rows[k]) <= BUDGET}
        asked = (
            {k for k in prefix if rows[k][0] <= BUDGET}
            if c["mode"] == "unit"
            else eligible
        )
        self.assertEqual(set(carts), asked)
        self.assertEqual(c["checks"], len(asked))
        completed = set()
        for item, seq in events.items():
            stamp = seq[0][1]
            self.ordered(c["begin"], stamp, min(c["finish"], end - 1))
            self.assertEqual(seq[0], ["write", stamp, int(item in asked), False])
            if item not in asked:
                self.assertEqual(len(seq), 1)
                continue
            q = seq[1][1]
            self.assertEqual(seq[1], ["quote", q])
            a, b, row = carts[item]
            unit, fee = rows[item]
            self.assertEqual(row, [item, unit, unit + fee, fee])
            self.ordered(stamp, q, a, b)
            self.assertGreater(end - q, 80)
            if b >= end:
                self.assertEqual(len(seq), 2)
                continue
            done = item in eligible
            self.assertEqual(len(seq), 4 if done else 3)
            t = seq[2][1]
            self.ordered(b, t, min(c["finish"], end - 1))
            self.assertEqual(seq[2], ["write", t, 1, done])
            if done:
                completed.add(item)
                r = seq[3][1]
                self.ordered(t, r, min(c["finish"], end - 1))
                self.assertEqual(seq[3], ["report", r, unit + fee])
        for a, _, _ in carts.values():
            self.assertLessEqual(sum(x <= a < y for x, y, _ in carts.values()), 4)
        self.assertEqual(len(completed), c["approved"])
        displayed = {x[0] for x in c["screen"]["writes"]}
        # The browser did not acknowledge one of the direct path's reports.
        # This is an observed discrepancy in this archive. A new study could
        # have different report results even with the same number of writes.
        missing = (
            {"X35"}
            if c["mode"] == "direct" and c["duration"] == 1000 and order[0] == "X34"
            else set()
        )
        self.assertEqual(displayed, completed - missing)
        self.assertTrue(missing <= completed)
        outcome = Counter(
            {
                "held": first_writes - len(asked),
                "late": c["n"] - first_writes,
                "over": len(asked - eligible),
                "reported": len(completed - missing),
                "failed": len(eligible - completed) + len(missing),
            }
        )
        self.assertEqual(c["outcomes"], dict(+outcome))
        self.assertEqual(
            c["replay"],
            dict(
                +Counter(
                    {
                        "closed": len(asked),
                        "duplicate": outcome["held"],
                        "late": outcome["late"],
                    }
                )
            ),
        )

    def test_saved_states_and_140_independent_carts(self):
        latency = []
        for shop in self.stores:
            for c in shop["cases"]:
                self.verify_carts(c, shop["order"])
                latency.extend(b - a for a, b, _ in c["carts"].values())
        self.assertEqual(
            (len(latency), min(latency), median(latency), max(latency)),
            (140, 190, 242.5, 365),
        )
        for key, total in (
            ("n", 10320),
            ("writes", 10036),
            ("checks", 140),
            ("approved", 115),
        ):
            self.assertEqual(sum(c[key] for c in self.cases), total)
        self.assertEqual(
            sum((Counter(c["outcomes"]) for c in self.cases), Counter()),
            {"held": 9757, "late": 423, "reported": 114, "over": 24, "failed": 2},
        )
        self.assertEqual(
            sum((Counter(c["replay"]) for c in self.cases), Counter()),
            {"closed": 140, "duplicate": 9757, "late": 423},
        )

    def verify_screen(self, c):
        x = c["screen"]
        duration = c["duration"]
        start = c["start"]
        gap = x["maxGap"]
        self.assertEqual((x["late"], x["remaining"]), (0, 0))
        self.ordered(0, x["first"], gap, 37)
        self.ordered(
            duration - 60, x["cleared"], duration - 1, duration + 120, x["last"]
        )
        self.assertLessEqual(x["last"], gap * x["frames"])
        writes = {}
        for item, price, t in x["writes"]:
            self.assertNotIn(item, writes)
            report, at, total = c["events"][item][-1]
            self.assertEqual(report, "report")
            self.assertEqual(total, c["carts"][item][2][2])
            self.assertLessEqual(total, BUDGET)
            self.assertEqual(price, f"{total:,}원")
            self.ordered(at, start + t, c["finish"])
            self.ordered(x["first"], t, duration - 61)
            writes[item] = (price, t)
        hits = Counter()
        for item, price, a, b, n in x["runs"]:
            self.assertIn(item, writes)
            expected, t = writes.pop(item)
            self.assertEqual(price, expected)
            self.ordered(t, a, b, x["cleared"])
            self.assertTrue(2 <= n <= x["frames"])
            self.assertLessEqual(a - t, gap)
            self.assertLessEqual(b - a, (n - 1) * gap)
            self.assertLessEqual(x["cleared"] - b, gap)
            for threshold in (0, 200, 500):
                if b - a >= threshold:
                    hits[threshold] += 1
        self.assertEqual(writes, {})
        return hits

    def test_predeadline_frames_and_thresholds_for_every_window(self):
        scores = Counter()
        for c in self.cases:
            for t, n in self.verify_screen(c).items():
                scores[c["duration"], t, c["mode"]] += n
        self.assertEqual(sum(c["screen"]["frames"] for c in self.cases), 3547)
        for t, row in (
            (0, [7, 8, 3, 8, 8]),
            (200, [3, 8, 2, 7, 8]),
            (500, [2, 4, 1, 3, 3]),
        ):
            self.assertEqual([scores[1000, t, m] for m in MODES], row)
            for d in (1500, 3000):
                self.assertEqual([scores[d, t, m] for m in MODES], [8] * 5)

    def test_expired_cart_completed_without_pixels_and_skipped_items(self):
        shop = self.stores[0]
        unit = shop["cases"][5]
        self.assertEqual(unit["carts"]["X38"][1] - unit["start"], 1010)
        self.assertEqual([e[0] for e in unit["events"]["X38"]], ["write", "quote"])
        direct = shop["cases"][7]
        self.assertEqual(
            direct["events"]["X35"][-1], ["report", direct["start"] + 925, 10000]
        )
        self.assertNotIn("X35", {r[0] for r in direct["screen"]["writes"]})
        for s in self.stores:
            c = next(
                c for c in s["cases"] if c["duration"] == 1000 and c["mode"] == "direct"
            )
            self.assertEqual(list(c["carts"]), s["order"][:2])
            self.assertEqual(c["outcomes"]["late"], 174 if s["swap"] else 249)
            self.assertGreater(c["finish"], c["until"])

    def test_detect_swapped_cart_invalid_replay_and_overstated_exposure(self):
        shop = self.stores[0]
        c = deepcopy(shop["cases"][0])
        c["carts"]["X34"][2][2] += 1
        with self.assertRaises(AssertionError):
            self.verify_carts(c, shop["order"])
        c = deepcopy(shop["cases"][0])
        c["replay"]["closed"] -= 1
        with self.assertRaises(AssertionError):
            self.verify_carts(c, shop["order"])
        c = deepcopy(shop["cases"][5])
        c["screen"]["runs"][-1][2] -= 200
        with self.assertRaises(AssertionError):
            self.verify_screen(c)
        c = deepcopy(shop["cases"][5])
        c["screen"]["writes"].append(c["screen"]["writes"][0])
        with self.assertRaises(AssertionError):
            self.verify_screen(c)


if __name__ == "__main__":
    unittest.main()
