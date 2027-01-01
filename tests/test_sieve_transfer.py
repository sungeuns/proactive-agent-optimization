"""Exercise the online seller calculation independently of the REES46 archive."""

import unittest
from itertools import product

from optional import sieve_transfer as study
from tools.sale_times import Invalid


class SieveTransfer(unittest.TestCase):
    def test_clipped_schedule_matches_first_two_for_all_possible_budgets(self):
        # Variations across a change of tariff, a gap and both sides of delivery cutoff.
        for waived in (False, True):
            for prices in product((0, 1850, 1999, 2000, 2100), repeat=4):
                rows = [
                    (t, 1, p)
                    for t, p in zip((26, 27, 28, 29), prices, strict=True)
                    if p
                ]
                total = {
                    (t, k): p
                    + (100 if t < 28 else 0)
                    + (250 if p <= 1999 and (t < 28 or not waived) else 0)
                    for t, k, p in rows
                }
                for rule, limit in (("drop2", 2199), ("five2", 2090)):
                    expected = {}
                    # A change to the union can only occur at a visible amount.
                    for cap in set(total.values()):
                        if cap <= limit:
                            due = [
                                key for key, amount in total.items() if amount <= cap
                            ]
                            expected.update({key: total[key] for key in due[:2]})
                    for policy in study.POLICIES.keys() - {"stale"}:
                        sent, stats = study.schedule(
                            rows,
                            {1: 2200},
                            rule,
                            policy,
                            lambda t, k, table=total: table[t, k],
                            {1} if waived else set(),
                        )
                        self.assertEqual(sent, expected, (rows, policy, rule, waived))
                        self.assertEqual(stats["posts"], len(expected))

    def test_version_change_same_unit_can_unlock_an_offer(self):
        rows = [(0, 1, 1000), (28, 1, 1000), (56, 1, 1000)]

        def quote(t, _):
            return 1250 if t == 28 else 1350

        exact, stats = study.schedule(rows, {1: 1300}, "drop2", "sku", quote, set())
        stale, _ = study.schedule(rows, {1: 1300}, "drop2", "stale", quote, set())
        self.assertEqual(exact, {(28, 1): 1250})
        self.assertEqual(stats["carts"], 3)
        self.assertEqual(stale, {})

    def test_lower_bound_first_equal_price_twice_then_no_cart(self):
        rows = [(0, 5, 2400), (1, 5, 2100), (2, 5, 2100), (28, 5, 2200)]
        calls = []

        def quote(t, k):
            calls.append((t, k))
            return 2200

        sent, stats = study.schedule(rows, {5: 2201}, "drop2", "sku_unit", quote, set())
        self.assertEqual(calls, [(1, 5)])
        self.assertEqual(sent, {(1, 5): 2200, (2, 5): 2200})
        self.assertEqual([stats[k] for k in ("over", "dominated", "reuse")], [1, 1, 1])

    def test_no_cross_product_sharing_without_a_class_contract(self):
        rows = [
            (28, 1, 1000),
            (28, 2, 1100),
            (28, 3, 1200),
            (29, 1, 2000),
            (30, 1, 1050),
        ]
        amounts = {
            (28, 1): 1250,
            (28, 2): 1350,
            (28, 3): 1200,
            (29, 1): 2000,
            (30, 1): 1300,
        }
        for method, charged in (("sku", 4), ("shared", 3)):
            sent, stats = study.schedule(
                rows,
                {1: 3000, 2: 3000, 3: 3000},
                "drop2",
                method,
                lambda t, k: amounts[t, k],
                {3},
            )
            self.assertEqual(sent, amounts)
            self.assertEqual(stats["carts"], charged)
        self.assertEqual(
            study.changes(rows + [(56, 3, 1200), (57, 3, 1200), (58, 3, 1300)]),
            {"first": 3, "both": 2, "same": 1, "unit": 1, "revision": 1},
        )

    def test_no_personal_data_in_public_schedule(self):
        slots = [{1: 2500}, {1: 2500}, {1: 2500}]
        daily = [{1: 3000}] * 10
        low = study.sample([[(1, 2400, 3000)]], daily, slots, set())["drop2"]
        high = study.sample([[(1, 2600, 3000)]] * 2, daily, slots, set())["drop2"]
        self.assertEqual(low["policies"], high["policies"])
        self.assertEqual(low["watch"]["first"], 0)
        self.assertEqual(high["watch"]["first"], 2)
        self.assertEqual(high["watch"]["second"], 2)

    def test_matching_costs_and_budget_in_whole_carts(self):
        data, existing = study.load(), study.old.load()
        for name, rate, rule in product(study.SCENARIOS, study.RATES, study.RULES):
            _, watches, policies = study.totals(data, name, rate, rule)
            counts, reference = study.old.totals(existing, name, rate)
            for setup in ("owner", "prior"):
                new = study.costs(counts, watches, policies, setup)
                old = study.old.costs(counts, reference, setup, True)
                self.assertEqual(new["poll"], old["poll"])
                self.assertEqual(new["previous"], old[rule])
                fixed = old[rule] - 3 * counts["prep"]
                for method in policies.keys() - {"stale"}:
                    carts = policies[method]["carts"]
                    self.assertEqual(new[method], fixed + 3 * carts)
                    self.assertEqual(
                        carts <= new["allowed"], old["poll"] >= 10 * new[method]
                    )

    def test_aggregate_rejects_lost_event_and_double_billing(self):
        for key in ("lost", "carts"):
            data = study.load()
            first = next(iter(data["windows"].values()))
            first["observed"]["10"]["drop2"]["policies"]["sku_shipping"][key] += 1
            with self.assertRaises(Invalid):
                study.check(data)


if __name__ == "__main__":
    unittest.main()
