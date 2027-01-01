"""Reconstruct the matched WooCommerce passes without starting PHP or a shop."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from itertools import product
from pathlib import Path
from statistics import median

from optional import gauge_store as lab

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results/measured/gauge-store.json"
PIN = "2299a634f15ef04fca6e78a3faa15739f2f5f02040c2c499d982ea965de582fc"
METHODS = ("rates", "total", "add", "api")
SCENES = (
    "same",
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
)
ZONES = ("04524", "63122")
SKUS = tuple(f"X{i:02}" for i in range(48))


def unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Repeated field in Gauge capture")
    return fields


def schedule():
    pairs = []
    for pos, name in enumerate(SCENES):
        first = pos % 4
        pairs.extend((name, mode) for mode in METHODS[first:] + METHODS[:first])
    return pairs


def invoice(shop, zone, scene, method, index):
    """Specify final tariff levels directly, independently of the change filter."""
    postage, packing = 301, 0
    if scene == "plus":
        postage = 302
    elif scene == "minus":
        postage = 300
    elif scene == "zone" and zone == "63122":
        postage = 271
    elif scene == "class" and index in range(shop, 48, 2):
        postage = 263
    elif scene == "single" and (zone, index) == ("63122", (23, 24)[shop]):
        postage = 266
    elif scene == "patch" and index in range(2, 48, 5):
        postage = 259 if zone == "63122" else 302
    elif scene == "across":
        postage = 241
    elif scene == "blend":
        postage = 276
        packing = 0 if method == "rates" else 5
    elif scene == "pack":
        packing = int(index in range(1, 48, 3) and method != "rates")
    elif scene == "added":
        packing = int(index in range(1, 48, 4) and method in ("add", "api"))
    elif index in range(3, 48, 4) and method == "api":
        if scene == "route":
            packing = 1
        if scene == "routeDrop":
            postage = 241
    return [postage, packing, 9700 + index + postage + packing]


class GaugeStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = RAW.read_bytes()
        cls.data = json.loads(cls.raw, object_pairs_hook=unique)
        cls.shops = cls.data["shops"]

    def methods(self, mode):
        return [s["cases"][scene][mode] for s, scene in product(self.shops, SCENES)]

    def test_pinned_inputs_and_balanced_order(self):
        self.assertEqual(sha256(self.raw).hexdigest(), PIN)
        self.assertEqual(lab.PIN, PIN)
        self.assertEqual(
            self.data["sources"],
            {
                name: sha256((ROOT / folder / name).read_bytes()).hexdigest()
                for folder, name in [
                    ("research", "gauge-plan.ko.md"),
                    ("optional", "gauge_store.php"),
                ]
            },
        )
        self.assertEqual(len(self.shops), 2)
        for j, shop in enumerate(self.shops):
            self.assertIs(shop["swap"], bool(j))
            self.assertEqual(shop["orders"], 0)
            self.assertEqual(
                shop["versions"],
                {
                    "wordpress": "7.2",
                    "woocommerce": "11.4.1",
                    "php": "8.5.4",
                    "database": "11.8.6",
                    "db_schema": "11.4.1",
                    "timezone": "Asia/Seoul",
                },
            )
            calls = [(name, m) for name, runs in shop["cases"].items() for m in runs]
            self.assertEqual(calls, schedule()[::-1] if j else schedule())
            self.assertEqual(len(set(calls)), 52)

    def test_independent_postage_packing_and_exact_checkout_totals(self):
        n = 0
        for j, shop in enumerate(self.shops):
            for name, mode in schedule():
                run = shop["cases"][name][mode]
                self.assertEqual(tuple(run["rows"]), ZONES)
                for zone, block in run["rows"].items():
                    self.assertEqual(tuple(block), SKUS)
                    for i, sku in enumerate(SKUS):
                        actual = block[sku]
                        self.assertTrue(all(type(x) is int for x in actual))
                        self.assertEqual(
                            actual,
                            invoice(j, zone, name, mode, i),
                            (j, zone, name, mode, sku),
                        )
                        self.assertEqual(actual[2] - sum(actual[:2]), 9700 + i)
                        n += 1
        self.assertEqual(n, 9984)

    def test_same_terms_and_one_won_crossing(self):
        for shop in self.shops:
            baseline = shop["cases"]["same"]
            for zone in ZONES:
                self.assertEqual(baseline["api"]["rows"][zone]["X00"], [301, 0, 10001])
                for mode in METHODS:
                    base = baseline[mode]["rows"][zone]
                    self.assertEqual(base, baseline["api"]["rows"][zone])
                    self.assertTrue(all(total > 10000 for _, _, total in base.values()))
                    lower = shop["cases"]["minus"][mode]["rows"][zone]
                    self.assertEqual(
                        [sku for sku, row in lower.items() if row[2] <= 10000], ["X00"]
                    )
                    self.assertEqual(lower["X00"][2], 10000)

    def test_total_error_differs_from_silent_change_and_new_eligibility(self):
        # Separate failure to notice a change from seeing one but quoting it wrong.
        expected = {
            "rates": (208, 400, 48, 20),
            "total": (144, 144, 48, 0),
            "add": (96, 96, 48, 0),
            "api": (0, 0, 0, 0),
        }
        for mode in METHODS:
            wrong = silent = missed = false = 0
            by_scene = Counter()
            for shop, scene, zone in product(self.shops, SCENES, ZONES):
                block = shop["cases"][scene]
                for sku in SKUS:
                    base = shop["cases"]["same"]["api"]["rows"][zone][sku][2]
                    target = block["api"]["rows"][zone][sku][2]
                    observed = block[mode]["rows"][zone][sku][2]
                    by_scene[scene] += target != base
                    wrong += observed != target
                    silent += observed == base and target != base
                    missed += target <= 10000 < observed
                    false += observed <= 10000 < target
            self.assertEqual(
                [by_scene[k] for k in SCENES],
                [0, 192, 192, 96, 96, 2, 40, 192, 192, 64, 48, 48, 48],
            )
            self.assertEqual((silent, wrong, missed, false), expected[mode])

    def test_fixed_probe_fanout_and_independent_followup_budget(self):
        # probes, triggered zones, marked, changed in marked, newly ≤10k in marked,
        # false candidates, fresh Store API follow-ups after usable API probes.
        all_methods = (52, 20, 960, 912, 374, 48, 960)
        expected = {
            "rates": [
                all_methods,
                (104, 22, 1056, 960, 412, 96, 1056),
                (2496, 28, 1002, 1002, 430, 0, 1002),
            ],
            "total": [
                all_methods,
                (104, 26, 1248, 1024, 412, 224, 1248),
                (2496, 32, 1066, 1066, 430, 0, 1066),
            ],
            "add": [
                all_methods,
                (104, 30, 1440, 1072, 412, 368, 1440),
                (2496, 36, 1114, 1114, 430, 0, 1114),
            ],
            "api": [
                (52, 20, 960, 912, 374, 48, 940),
                (104, 30, 1440, 1072, 412, 368, 1380),
                (2496, 44, 1210, 1210, 478, 0, 0),
            ],
        }
        for mode in METHODS:
            for k, limit in zip((1, 2, 48), expected[mode], strict=True):
                stats = Counter()
                sample = set(SKUS[:k])
                for shop, scene, zone in product(self.shops, SCENES, ZONES):
                    cases = shop["cases"]
                    base = cases["same"]["api"]["rows"][zone]
                    current = cases[scene]["api"]["rows"][zone]
                    read = cases[scene][mode]["rows"][zone]
                    changed = {x for x in SKUS if current[x][2] != base[x][2]}
                    entered = {x for x in changed if current[x][2] <= 10000}
                    alarm = {x for x in sample if read[x][2] != base[x][2]}
                    marked = alarm if k == 48 else set(SKUS) if alarm else set()
                    if scene == "same":
                        self.assertFalse(marked)
                    stats.update(
                        probes=k,
                        triggers=bool(alarm),
                        marked=len(marked),
                        changed=len(marked & changed),
                        entered=len(marked & entered),
                        unnecessary=len(marked - changed),
                        extra=len(marked - sample if mode == "api" else marked),
                    )
                self.assertEqual(tuple(stats.values()), limit, (mode, k))

    def test_instrumentation_and_initialization_writes(self):
        # Hook order is add_to_cart, cart_updated, package_rates, calculate_fees.
        # Writes are counted SQL statements, not affected rows or permanent changes.
        hooks_and_reads = {
            "rates": ([0, 0, 96, 0], 294),
            "total": ([0, 192, 96, 96], 298),
            "add": ([96, 96, 96, 96], 395),
            "api": ([96, 193, 96, 193], 397),
        }
        statements = Counter()
        for shop_index, store in enumerate(self.shops):
            calls = schedule()[::-1] if shop_index else schedule()
            for sequence, (scene, mode) in enumerate(calls):
                record = store["cases"][scene][mode]
                self.assertEqual(
                    set(record),
                    {
                        "rows",
                        "counts",
                        "writes",
                        "reads",
                        "elapsed",
                        "spans",
                        "n",
                        "wall",
                    },
                )
                callbacks, other = hooks_and_reads[mode]
                guests = 96 if mode in ("api", "add") else 0
                self.assertEqual(record["n"], guests)
                self.assertEqual(record["counts"], callbacks)
                self.assertTrue(
                    all(
                        type(x) is int
                        for x in [*record["counts"], record["n"], record["reads"]]
                    )
                )
                # Two extra INSERTs and two other statements only on each
                # store's first pass, whichever mode ran first.
                writes = {"DELETE-session": 97} if guests else {}
                if sequence == 0:
                    writes["INSERT-option"] = 2
                self.assertEqual(record["writes"], writes or [])
                self.assertEqual(record["reads"], other + 2 * (sequence == 0))
                statements.update(record["writes"])
        self.assertEqual(statements, {"INSERT-option": 4, "DELETE-session": 5044})

    def test_runtime_rejects_changed_cart_or_inconsistent_measurements(self):
        # Exercise the fixture's own verifier separately, using in-memory copies.
        lab.check(self.data)
        for fault in ("wrong_scope", "missing_fee", "missing_guest", "hook", "clock"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                run = deepcopy(self.shops[1]["cases"]["route"]["api"])
                if fault == "wrong_scope":
                    run["rows"]["04524"].pop("X00")
                elif fault == "missing_fee":
                    # Still adds up, but a request-specific 1 won fee disappeared.
                    run["rows"]["63122"]["X03"] = [301, 0, 10004]
                elif fault == "missing_guest":
                    run["n"] -= 1
                elif fault == "hook":
                    run["counts"][2] -= 1
                else:
                    run["elapsed"] = sum(run["spans"]) - 1
                lab.check_run(run, "route", "api", True)

    def test_raw_durations_and_nearest_rank(self):
        # Three distinct distributions, in ns. Each process contains 96 spans.
        expected = {
            "rates": (
                (201784708.5, 218712104),
                (519106505, 547125478),
                (2046620.5, 2455207),
            ),
            "total": (
                (228696495, 250574554),
                (550317782.5, 585669339),
                (2327247, 2941876),
            ),
            "add": (
                (276966694.5, 306766606),
                (595163799.5, 636995686),
                (2822606.5, 3373452),
            ),
            "api": (
                (609816980, 668972840),
                (925811629.5, 1009274802),
                (6211539.5, 7769960),
            ),
        }
        for mode in METHODS:
            calls = self.methods(mode)
            self.assertEqual(len(calls), 26)
            for record in calls:
                spans = record["spans"]
                elapsed, wall = record["elapsed"], record["wall"]
                self.assertEqual(len(spans), 96)
                self.assertTrue(
                    all(type(x) is int and x > 0 for x in [*spans, elapsed, wall])
                )
                self.assertLess(sum(spans), elapsed)
                self.assertLess(elapsed, wall)
            values = (
                [r["elapsed"] for r in calls],
                [r["wall"] for r in calls],
                [ns for r in calls for ns in r["spans"]],
            )
            for timings, stats in zip(values, expected[mode], strict=True):
                p95 = sorted(timings)[len(timings) - 1 - len(timings) // 20]
                self.assertEqual((median(timings), p95), stats)
