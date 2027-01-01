import copy
import hashlib
import json
import random
import unittest
from collections import Counter, defaultdict
from fractions import Fraction
from math import ceil

from optional import dispatch_demand as d


def direct(watches, index, size, field):
    groups = defaultdict(list)
    for watch in watches:
        scope = watch[field] if field is not None else 0
        groups[(scope, index[watch[2]] // size)].append(watch)
    counts = [len(values) for values in groups.values()]
    hits = [sum(w[-1] for w in values) for values in groups.values()]
    items = [len({w[2] for w in values}) for values in groups.values()]
    lengths = [min(size, len(index) - page * size) for _, page in groups]
    out = {
        "docs": len(groups),
        "products": sum(items),
        "watches": len(watches),
        "firsts": sum(hits),
        "rows": sum(lengths),
        "rowsRepeated": sum(
            n * length for n, length in zip(counts, lengths, strict=True)
        ),
    }
    for key, sizes in (("products", items), ("watches", counts)):
        dist = {
            "single": sizes.count(1),
            "p50": sorted(sizes)[ceil(len(sizes) * 0.50) - 1],
            "p95": sorted(sizes)[ceil(len(sizes) * 0.95) - 1],
            "max": max(sizes),
        }
        for cut in (8, 10, 16, 100, 128, 512):
            subset = [i for i, n in enumerate(sizes) if n >= cut]
            dist[str(cut)] = {
                "docs": len(subset),
                "watches": sum(counts[i] for i in subset),
                "firsts": sum(hits[i] for i in subset),
            }
        out[key + "PerDoc"] = dist
    return out


class DispatchDemand(unittest.TestCase):
    def test_repeated_item_and_last_short_page(self):
        index = d.catalog({k: 1 for k in range(101)}, "id")
        watches = [(j, j % 8, 1, j == 0) for j in range(100)]
        watches.extend([(0, 0, 2, True), (0, 0, 100, False)])
        out = {h: d.Counts() for h in d.HOSTS}
        d.count_day(out, watches, index, 100)
        row = out["shared"].summary()
        self.assertEqual(row["rows"], 101)
        self.assertEqual(row["rowsRepeated"], 10101)
        self.assertEqual(row["watchesPerDoc"]["100"]["firsts"], 2)
        self.assertEqual(row["productsPerDoc"]["10"]["firsts"], 0)
        self.assertEqual(row["products"], 3)
        self.assertEqual(out["device"].summary()["docs"], 101)
        self.assertEqual(out["split"].summary()["docs"], 9)

    def test_frozen_order_and_percentile_ties(self):
        prices = {4: 1, 2: 2, 9: 2, 0: 1}
        self.assertEqual(list(d.catalog(prices, "popular")), [2, 9, 0, 4])
        self.assertEqual(list(d.catalog(prices, "id")), [0, 2, 4, 9])
        self.assertEqual(d.quantile(Counter({1: 19, 4: 1}), 95), 1)
        self.assertEqual(d.quantile(Counter({1: 18, 4: 2}), 95), 4)
        self.assertEqual(d.quantile(Counter(), 95), 0)

    def test_draw_omissions_oversubscription_and_first_day_inclusion(self):
        users = [
            (0, 4, [(7, 2, True, False), (9, 1, False, True), (3, 0, True, False)]),
            (1, 2, [(7, 1, True, True)]),
            (10, 5, [(3, 0, True, False)]),
        ]
        panels = [{7: 95}, {7: 90, 3: 0}, {7: 90, 3: 100}]
        runs = list(d.workloads(users, panels))
        self.assertEqual([r[0] for r in runs], [1] * 3 + [10] * 3 + [100] * 3)
        self.assertEqual([len(r[1]) for r in runs], [2, 2, 1, 3, 2, 1, 4, 3, 2])
        self.assertEqual([r[2]["hit"] for r in runs], [0, 1, 0, 1, 1, 0, 1, 1, 0])
        self.assertEqual(sum(r[2]["missing"] for r in runs), 4)
        self.assertEqual(sum(r[2]["ambiguous"] for r in runs), 4)
        self.assertEqual(sum(r[2]["people"] for r in runs), 6)

    def test_independent_group_by_page(self):
        rng = random.Random(39)
        catalog = d.catalog({k: rng.randrange(1, 90) for k in range(501)}, "popular")
        for size in (100, 500, 2000):
            for n in (5, 73, 120):
                watches = [
                    (owner, owner % 8, item, rng.randrange(9) == 0)
                    for owner in range(n)
                    for item in rng.sample(list(catalog), rng.randint(1, 140))
                ]
                expected = {h: d.Counts() for h in d.HOSTS}
                d.count_day(expected, watches, catalog, size)
                for scope, field in (("device", 0), ("split", 1), ("shared", None)):
                    self.assertEqual(
                        expected[scope].summary(), direct(watches, catalog, size, field)
                    )

    def test_layout_thresholds_checked_against_all_six_choices(self):
        for sample in json.loads(d.OUT.read_bytes()).values():
            cases = sample["cases"]
            for rate in (1, 10, 100):
                for host in d.HOSTS:
                    options = {
                        k: (lo, hi) for k, lo, hi in d.frontier(cases, rate, host)
                    }
                    probes = [0, 1, 10, 55, 57, 60, 80, 160, 200, 1000, 10**8]
                    for lo, hi in options.values():
                        probes.extend([lo, (lo + hi) / 2 if hi is not None else lo + 1])
                    for per_doc in probes:
                        cost = {
                            key.split("-", 1)[1]: r[host]["rows"]
                            + per_doc * r[host]["docs"]
                            for key, r in cases.items()
                            if key.startswith(f"{rate}-")
                        }
                        choices = {
                            k for k, v in cost.items() if v == min(cost.values())
                        }
                        reported = {
                            k
                            for k, (lo, hi) in options.items()
                            if lo <= per_doc and (hi is None or per_doc <= hi)
                        }
                        self.assertEqual(reported, choices)
        six = {
            f"1-{o}-{n}": {"device": {"rows": n, "docs": 1}}
            for o in d.ORDERS
            for n in d.SIZES
        }
        self.assertEqual(
            list(d.frontier(six, 1, "device")),
            [("id-100", Fraction(0), None), ("popular-100", Fraction(0), None)],
        )

    def test_aggregates_and_tampered_counters(self):
        raw = d.OUT.read_bytes()
        data = json.loads(raw)
        d.validate(data)
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "bc3a6d9de6733e44e5a3967dd72be65d369fdd2608675e636dfae157fb721ebb",
        )
        for key in ("rows", "products", "firsts"):
            changed = copy.deepcopy(data)
            changed["cosmetics_november"]["cases"]["10-id-100"]["shared"][key] += 1
            with self.assertRaises(ValueError):
                d.validate(changed)
        entry = data["cosmetics_november"]["cases"]["10-id-100"]["split"]
        entry["productsPerDoc"]["100"]["watches"] += entry["watches"]
        with self.assertRaises(ValueError):
            d.validate(data)
