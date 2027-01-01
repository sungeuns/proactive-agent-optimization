"""An independent threshold-union oracle and adversarial price paths."""

import copy
import unittest
from itertools import product

from optional import sieve_demand as m


def threshold_union(prices, cap):
    """Any integer budget is equivalent to one of the realized prices below cap."""
    first_two = set()
    for ceiling in set(prices.values()):
        if ceiling <= cap:
            first_two.update([t for t, value in prices.items() if value <= ceiling][:2])
    return [(t, prices[t]) for t in sorted(first_two)]


class SellerEffort(unittest.TestCase):
    def test_all_thresholds_for_all_paths(self):
        for values in product((None, 0, 1600, 1999, 2000), repeat=4):
            for times in ((27, 28, 55, 56), (28, 29, 30, 31)):
                path = [None] * 57
                for tick, unit in zip(times, values):
                    path[tick] = unit
                for free in (False, True):
                    prices = {}
                    for t in times:
                        if path[t]:
                            inside = 28 <= t < 56
                            freight = (
                                250 if path[t] < 2000 and not (free and inside) else 0
                            )
                            prices[t] = path[t] + freight + (0 if inside else 100)
                    for cap in (1950, 2000, 2400):
                        expected = threshold_union(prices, cap)
                        for mode in m.METHODS:
                            charged = []

                            def quote(t, charged=charged, prices=prices):
                                charged.append(t)
                                return prices[t]

                            actual, stats = m.filter_prices(path, cap, mode, quote)
                            self.assertEqual(
                                actual, expected, (values, times, mode, cap, free)
                            )
                            self.assertEqual(sum(stats.values()), len(prices))
                            self.assertEqual(len(charged), stats["carts"])
                            self.assertEqual(charged, sorted(set(charged)))

    def test_quote_only_when_needed_and_count_ties(self):
        path = [1700, 1600, 1600, 1600, 1500, 1600]
        # A lookup for a pruned observation would raise KeyError.
        quotes = {1: 1950, 2: 1950, 4: 1850}
        rows, counts = m.filter_prices(path, 1950, "required_rank", quotes.__getitem__)
        self.assertEqual(rows, list(quotes.items()))
        self.assertEqual(counts, {"carts": 3, "above": 1, "dominated": 2, "reuse": 0})
        self.assertEqual(m.lower(1999, 27, "freight"), 2249)
        self.assertEqual(m.lower(2000, 27, "required"), 2100)
        self.assertEqual(m.lower(1999, 28, "required"), 1999)

    def test_invalidation_and_sku_separation(self):
        prefix = [None] * 28
        for gap in (None, 0):
            path = prefix + [1600, gap, 1599, 2000] + [None] * 24 + [1000]
            for freight in (0, 250):
                prices = {28: 1600 + freight, 30: 1599 + freight, 31: 2000, 56: 1350}
                for mode, count in [
                    ("revision", 3),
                    ("required_reuse", 2),
                    ("required_reset", 3),
                ]:
                    actual, stats = m.filter_prices(
                        path, 2200, mode, prices.__getitem__
                    )
                    self.assertEqual(actual, threshold_union(prices, 2200))
                    self.assertEqual(stats["carts"], count)
        same_sku_price = [{1: 1600, 2: 1600}] * 2
        table = m.tally({1, 2}, [{1: 1550, 2: 1550}], [{}] * 28 + same_sku_price, {1})
        self.assertEqual(table["catalog"]["posts_five"], 2)
        self.assertEqual(table["five"]["required_reuse"]["carts"], 2)

    def test_invalid_guarantees_can_hide_a_valid_price(self):
        prices = {28: 1250, 29: 1000}
        path = [None] * 28 + [1000, 1000]
        # Waiver changes without a revision. No missing tick can signal this.
        direct = m.filter_prices(path, 1100, "required_rank", prices.__getitem__)[0]
        self.assertEqual(direct, [(29, 1000)])
        for policy in ("required_reuse", "required_reset"):
            self.assertEqual(
                m.filter_prices(path, 1100, policy, prices.__getitem__)[0], []
            )
        # A falsely certified mandatory fee suppresses the very quote that could refute it.
        self.assertEqual(
            m.filter_prices([1000], 1250, "freight_rank", lambda _: 1250)[0],
            [(0, 1250)],
        )
        self.assertEqual(
            m.filter_prices([1000], 1250, "required_rank", self.fail)[0], []
        )
        with self.assertRaises(ValueError):
            m.filter_prices([1000], 1350, "required_rank", lambda _: 1250)

    def test_archive_and_budgets(self):
        archive = m.load()
        result = m.totals(archive)
        self.assertEqual(
            result["catalog"],
            {
                "products": 6747,
                "days": 56015,
                "valid": 232874,
                "missing": 225224,
                "conflict": 698,
                "posts_five": 2222,
                "posts_drop": 3500,
            },
        )
        self.assertEqual(
            result["five"]["required_reuse"],
            {"carts": 5923, "above": 148916, "dominated": 5094, "reuse": 72941},
        )
        self.assertEqual(result["drop"]["required_reuse"]["carts"], 5959)
        base = m.stow.totals(m.stow.load())
        self.assertEqual(m.poll(base), 341483)
        self.assertEqual(m.poll(base, known=True), 320876)
        self.assertEqual(m.costs(base, "five", base["seller"]), 11209)
        self.assertEqual(m.costs(base, "five", 232874), 709687)
        self.assertEqual(m.costs(base, "five", 5923), 28834)
        self.assertEqual(m.costs(base, "drop", 5959), 29950)
        self.assertEqual(m.costs(base, "five", 5923, extra=6747), 35581)
        for known, ceiling in [(False, 7694), (True, 7007)]:
            target = m.poll(base, known=known) // 10
            self.assertLessEqual(m.costs(base, "five", ceiling), target)
            self.assertGreater(m.costs(base, "five", ceiling + 1), target)
        broken = copy.deepcopy(archive)
        broken["months"]["2019-Nov"]["five"]["required_reuse"]["carts"] += 1
        with self.assertRaises(ValueError):
            m.check(broken)


if __name__ == "__main__":
    unittest.main()
