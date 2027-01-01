"""Cross-check hidden changes by matching each budget's actual first two hits."""

import unittest
from collections import Counter
from itertools import combinations

from optional import sieve_fault as fault


def calendar(prices, cap):
    # Every distinct eligible price can introduce a new set of affordable ticks.
    # Track the designated private budget even if it occurs nowhere in prices.
    published = set()
    for budget in {10000, *[p for p in prices if p <= cap]}:
        hits = [i for i, p in enumerate(prices) if p <= budget][:2]
        published.update((i, prices[i]) for i in hits)
        if budget == 10000:
            private = (hits + [None, None])[:2]
    return published, *private


class TestSieveFault(unittest.TestCase):
    def test_independent_merchant_reconstruction(self):
        data = fault.load()
        counts = {m: Counter() for m in fault.MODES}
        variations = 0
        for shop in fault.sieve.load()["shops"]:
            cases = shop["cases"]
            for i, row in enumerate(cases[0]["items"]):
                sku = row[0]
                prices = [c["seller"]["full"][2][sku][2] for c in cases]
                baseline = calendar(prices, 10000 + i)
                for t, c in enumerate(cases):
                    _, unit, low, high, _ = c["items"][i]
                    flags = set()
                    for fee in (low, high):
                        if prices[t] == unit + fee:
                            continue
                        variations += 1
                        changed = prices.copy()
                        changed[t] = unit + fee
                        candidate = calendar(changed, 10000 + i)
                        for j, name in enumerate(("public", "first", "second")):
                            if candidate[j] != baseline[j]:
                                flags.add(name)
                        if candidate[1:] != baseline[1:]:
                            flags.add("either")
                    for mode, count in counts.items():
                        if mode in c["seller"] and sku in c["seller"][mode][2]:
                            continue
                        count.update(flags)
                        if (
                            t > 0
                            and unit == cases[t - 1]["items"][i][1]
                            and "public" in flags
                        ):
                            count["steady_public"] += 1
        self.assertEqual((data["mutations"], variations), (2952, 2952))
        for mode, count in counts.items():
            for key in ("public", "first", "second", "either", "steady_public"):
                self.assertEqual(data["modes"][mode][key], count[key])
        self.assertEqual([counts[m]["public"] for m in fault.MODES], [0, 0, 306, 877])
        self.assertEqual([counts[m]["either"] for m in fault.MODES], [0, 0, 59, 254])

    def test_exhaustive_samples(self):
        for draws in range(9):
            chosen = list(combinations(range(8), draws))
            stats = fault.sampling(8, draws)
            for n in (1, 5):
                misses = sum(set(s).isdisjoint(range(n)) for s in chosen)
                self.assertEqual(
                    stats["miss_per_trillion"][str(n)],
                    round(misses * 10**12 / len(chosen)),
                )
        with self.assertRaises(ValueError):
            fault.sampling(8, 9)

    def test_price_only_and_reordered_opportunities(self):
        self.assertEqual(
            fault.probe([9998, 9999], 10000, 0, [9997]), {"amount", "public"}
        )
        self.assertEqual(
            fault.probe([10001, 10000, 10000], 10000, 0, [10000]),
            {"public", "first", "second", "either", "schedule", "spurious", "missing"},
        )
        self.assertFalse(fault.probe([9999, 9999, 10000], 10000, 2, [9999, 10001]))

    def test_remaining_budget(self):
        result = fault.load()
        self.assertEqual(result["budget"], 153)
        shared = result["modes"]["shared"]
        self.assertEqual(shared["target_sample"]["draws"] + shared["paid"], 153)
        self.assertEqual(shared["public_uncovered_min"], 749)
        self.assertEqual(shared["either_uncovered_min"], 126)
