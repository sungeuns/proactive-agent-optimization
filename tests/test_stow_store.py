"""Audit the preserved WooCommerce payload summaries against the earlier single-cart records."""

import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured"
PIN = "949d4cd075996847b89285251a665efc118d5684964892b5553474a5ed487f24"
GAUGE = "2299a634f15ef04fca6e78a3faa15739f2f5f02040c2c499d982ea965de582fc"
SCREEN = "e304a993ddb200b6b88ec7b30559833af1324d44b658bed8e91c5fa41d12d9ff"
WIDTH = {"plain": 1, "fresh": 1, "ready": 1, "joined": 4, "pair": 2, "classpair": 2}
KEYS = tuple(f"X{i:02d}" for i in range(48))
UNIT = {sku: 9700 + i for i, sku in enumerate(KEYS)}
CHANGES = [
    "plus",
    "minus",
    "zone",
    "class",
    "single",
    "patch",
    "across",
    "blend",
    "pack",
    "added",
    "route",
    "routeDrop",
]
LIMIT = 10000


def distinct(fields):
    pairs = dict(fields)
    if len(pairs) != len(fields):
        raise ValueError("duplicate field")
    return pairs


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name):
    return json.loads((DATA / name).read_bytes(), object_pairs_hook=distinct)


def groups(mode):
    keys = KEYS[::2] + KEYS[1::2] if mode == "classpair" else KEYS
    for i in range(0, len(keys), WIDTH[mode]):
        yield keys[i : i + WIDTH[mode]]


def allocate(units, extra, split):
    # Split one won at a time, round robin in request order.
    if split:
        prices = units.copy()
        keys = tuple(units)
        for i in range(extra):
            prices[keys[i % len(keys)]] += 1
        return prices
    return {sku: price + extra for sku, price in units.items()}


def compare(out, values, truth):
    for sku, actual in values.items():
        expected = truth[sku][2]
        out["exacts"] += actual == expected
        out["under"] += actual < expected
        out["over"] += actual > expected
        out["eligible"] += expected <= LIMIT
        out["equal_limit"] += actual == LIMIT
        out["pass"] += actual <= LIMIT
        out["fp"] += actual <= LIMIT < expected
        out["fn"] += expected <= LIMIT < actual
        out["abs"] += abs(actual - expected)
        out["worst"] = max(out["worst"], abs(actual - expected))


class StowLedger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load("stow-store.json")
        cls.old = load("gauge-store.json")["shops"]
        cls.previous = load("gauge-screen.json")["shops"]

    def cases(self):
        for shop, old, previous in zip(
            self.data["shops"], self.old, self.previous, strict=True
        ):
            truths = {c["scene"]: c["truth"] for c in previous["cases"]}
            truths["same"] = old["cases"]["same"]["api"]["rows"]["63122"]
            for case in shop["cases"]:
                yield case["scene"], case["paths"], truths[case["scene"]]

    def test_original_hashes(self):
        self.assertEqual(digest(DATA / "stow-store.json"), PIN)
        self.assertEqual(digest(DATA / "gauge-screen.json"), SCREEN)
        self.assertEqual(digest(DATA / "gauge-store.json"), GAUGE)
        sources = (
            "research/stow-plan.ko.md",
            "research/stow-classes-plan.ko.md",
            "optional/stow_store.php",
            "optional/gauge_store.php",
            "results/measured/gauge-screen.json",
        )
        self.assertEqual(
            self.data["sources"], {Path(p).name: digest(ROOT / p) for p in sources}
        )
        raw = (DATA / "stow-store.json").read_bytes().lower()
        for denied in (
            b"nonce",
            b"cart-token",
            b"cookie",
            b"billing_address",
            b"shipping_address",
            b"authorization",
            b"session_id",
        ):
            self.assertNotIn(denied, raw)

    def test_timeline_and_isolated_prices(self):
        self.assertEqual(len(self.data["shops"]), 2)
        for i, shop in enumerate(self.data["shops"]):
            self.assertIs(shop["swap"], bool(i))
            self.assertEqual(shop["orders"], 0)
            self.assertEqual(shop["versions"], self.previous[i]["versions"])
            self.assertEqual(shop["versions"], self.old[i]["versions"])
            self.assertEqual(
                [c["scene"] for c in shop["cases"]],
                ["same"] + (CHANGES[::-1] if i else CHANGES),
            )
        for scene, paths, truth in self.cases():
            self.assertEqual(set(paths), set(WIDTH))
            if scene == "same":
                self.assertEqual(truth, {k: [301, 0, UNIT[k] + 301] for k in KEYS})
            for mode in ("plain", "fresh", "ready"):
                found = {}
                for row in paths[mode]:
                    (sku,) = row["units"]
                    self.assertNotIn(sku, found)
                    found[sku] = [row["ship"], row["fees"], row["total"]]
                self.assertEqual(found, truth)

    def test_group_membership_fees_and_free_shipping(self):
        rates = Counter()
        for _, paths, truth in self.cases():
            for mode in WIDTH:
                for keys, row in zip(groups(mode), paths[mode], strict=True):
                    self.assertEqual(tuple(row["units"]), keys)
                    self.assertEqual(row["units"], {k: UNIT[k] for k in keys})
                    # PHP asserts quantity at ingestion. Reconstruct one unit
                    # per distinct SKU from the preserved summary.
                    subtotal = sum(UNIT[k] for k in keys)
                    free = subtotal >= 20000
                    rate = "free_shipping" if free else "flat_rate"
                    self.assertEqual(row["rate"], rate)
                    rates[rate] += 1
                    self.assertEqual(free, mode == "joined")
                    # The synthetic cart rule uses the first item for its
                    # surcharge, so compare it with the prior single cart.
                    ship, fee, _ = truth[keys[0]]
                    self.assertEqual(row["ship"], 0 if free else ship)
                    self.assertEqual(row["fees"], fee)
                    self.assertEqual(row["total"], subtotal + row["ship"] + row["fees"])
                    for field in ("ship", "fees", "total", "changes", "ns"):
                        self.assertIs(type(row[field]), int)
                    self.assertGreater(row["ns"], 0)
        self.assertEqual(rates, Counter(flat_rate=4992, free_shipping=312))

    def test_outer_calls_payload_bytes_and_changes(self):
        expected = {
            "plain": [
                ("cart", 200),
                ("cart/update-customer", 200),
                ("cart/add-item", 201),
            ],
            "ready": [("batch", 207)],
        }
        results = []
        for mode, size in WIDTH.items():
            carts = outer = changes = payload = 0
            for _, paths, _ in self.cases():
                for r in paths[mode]:
                    self.assertEqual(r["changes"], size + 1)
                    self.assertEqual(
                        [(route, status) for route, status, _ in r["calls"]],
                        expected.get(mode, [("cart", 200), ("batch", 207)]),
                    )
                    for _, _, length in r["calls"]:
                        self.assertIs(type(length), int)
                        self.assertGreater(length, 0)
                        payload += length
                    carts += 1
                    outer += len(r["calls"])
                    changes += r["changes"]
            results.append((carts, outer, changes, payload))
        self.assertEqual(
            results,
            [
                (1248, 3744, 2496, 6150813),
                (1248, 2496, 2496, 7162941),
                (1248, 1248, 2496, 5907375),
                (312, 624, 1560, 7314395),
                (624, 1248, 1872, 6448846),
                (624, 1248, 1872, 6462334),
            ],
        )

    def test_allocation_price_error_and_affordability(self):
        records = {}
        for mode in WIDTH:
            for split in (False, True):
                outcome = Counter()
                for _, paths, truth in self.cases():
                    for row in paths[mode]:
                        proposed = allocate(
                            row["units"], row["ship"] + row["fees"], split
                        )
                        if split:
                            self.assertEqual(sum(proposed.values()), row["total"])
                        compare(outcome, proposed, truth)
                self.assertEqual(outcome["eligible"], 278)
                columns = [
                    "exacts",
                    "under",
                    "over",
                    "equal_limit",
                    "pass",
                    "fp",
                    "fn",
                    "abs",
                    "worst",
                ]
                records[mode, split] = tuple(outcome[k] for k in columns)
        exact = (1248, 0, 0, 7, 278, 0, 0, 0, 0)
        for mode in ("plain", "fresh", "ready"):
            for split in (False, True):
                self.assertEqual(records.pop((mode, split)), exact)
        self.assertEqual(
            records,
            {
                ("joined", False): (0, 1248, 0, 0, 1248, 970, 0, 360482, 302),
                ("joined", True): (0, 1248, 0, 0, 1248, 970, 0, 360866, 302),
                ("pair", False): (1074, 99, 75, 7, 254, 28, 52, 4254, 60),
                ("pair", True): (0, 1248, 0, 0, 1248, 970, 0, 179801, 172),
                ("classpair", False): (1122, 49, 77, 7, 254, 9, 33, 2430, 60),
                ("classpair", True): (0, 1248, 0, 0, 1248, 970, 0, 179693, 172),
            },
        )

    def test_when_a_one_shot_confirmation_would_be_spent(self):
        # Project only the decision to open an individual cart. Skip the
        # original registration price. Read real eligibility at that time.
        for mode, width in WIDTH.items():
            for split in (False, True):
                tally = Counter()
                for shop in self.data["shops"]:
                    actual = {}
                    proposed = {}
                    for t, case in enumerate(shop["cases"][1:], 1):
                        for row in case["paths"]["plain"]:
                            (sku,) = row["units"]
                            if row["total"] <= LIMIT:
                                actual.setdefault(sku, t)
                        for row in case["paths"][mode]:
                            amounts = allocate(
                                row["units"], row["ship"] + row["fees"], split
                            )
                            for sku, amount in amounts.items():
                                if amount <= LIMIT:
                                    proposed.setdefault(sku, t)
                    self.assertEqual(set(actual), set(KEYS))
                    self.assertEqual(set(proposed), set(KEYS))
                    for sku in KEYS:
                        t = proposed[sku]
                        tally[
                            "early"
                            if t < actual[sku]
                            else "late"
                            if t > actual[sku]
                            else "first"
                        ] += 1
                        checked = shop["cases"][t]["paths"]["plain"][KEYS.index(sku)]
                        tally["within"] += checked["total"] <= LIMIT
                target = (96, 0, 0, 96)
                if width > 1:
                    target = (12, 84, 0, 12)
                    if not split and mode == "pair":
                        target = (80, 4, 12, 92)
                    elif not split and mode == "classpair":
                        target = (83, 1, 12, 95)
                self.assertEqual(
                    tuple(tally[k] for k in ("first", "early", "late", "within")),
                    target,
                )

    def test_identical_shipping_class_is_not_enough(self):
        cases = self.data["shops"][0]["cases"]
        patch = cases[6]
        self.assertEqual(patch["scene"], "patch")
        (pair,) = [row for row in patch["paths"]["classpair"] if "X39" in row["units"]]
        self.assertEqual(tuple(pair["units"]), ("X37", "X39"))
        self.assertEqual(pair["units"]["X39"] + pair["ship"] + pair["fees"], 9998)
        self.assertEqual(patch["paths"]["plain"][39]["total"], 10040)
        self.assertEqual(
            [
                i
                for i, c in enumerate(cases)
                if c["paths"]["plain"][39]["total"] <= LIMIT
            ],
            [7, 12],
        )
