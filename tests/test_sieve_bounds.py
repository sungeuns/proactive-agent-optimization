"""Independent checks of immediate seller quote lower bounds."""

import unittest
from itertools import product

from optional import sieve_bounds as bounds


def current_output(path, fees, cap):
    if path[-1] is None:
        return None
    price = path[-1][0] + fees[path[-1][1]]
    preceding = (row[0] + fees[row[1]] for row in path[:-1] if row is not None)
    if price <= cap and sum(prior <= price for prior in preceding) < 2:
        return price
    return None


class TestSieveBounds(unittest.TestCase):
    def test_plan_and_history_counts(self):
        data = bounds.load()
        # Count choices for a fixed true value by multiplying independent
        # choices of lower and upper endpoint, plus a missing observation.
        choices = [
            1 + 2 * ((a + 1) * (3 - a) + (b + 1) * (3 - b))
            for a, b in product(range(3), repeat=2)
        ]
        self.assertEqual(len(data["rows"]), 4)
        for size, row in enumerate(data["rows"]):
            count = 5 * sum(n**size for n in choices)
            observed = (
                5 * size * sum((n - 1) * n ** (size - 1) for n in choices)
                if size
                else 0
            )
            self.assertEqual(row["histories"], count)
            self.assertEqual(row["prefixes"], count * size)
            self.assertEqual(row["observed"], observed)
            self.assertEqual(row["histories"] + row["excluded"], 45 * 25**size)
        totals = {
            name: sum(row[name] for row in data["rows"])
            for name in ("quotes", "silent_quotes", "published", "subset_checks")
        }
        self.assertEqual(
            totals,
            {
                "quotes": 129116,
                "silent_quotes": 26658,
                "published": 212142,
                "subset_checks": 1155870,
            },
        )

    def test_independent_four_ticks_three_keys(self):
        # Test a different alphabet and time horizon. At each tick branch on
        # all still possible values for the current fee, with no mask search.
        events = (
            None,
            (0, 0, 0, 2),
            (1, 1, 0, 2),
            (2, 2, 0, 2),
            (0, 1, 1, 2),
            (0, 0, 0, 1),
        )
        for actual in product(range(3), repeat=3):
            feasible = [e for e in events if e is None or e[2] <= actual[e[1]] <= e[3]]
            for path in product(feasible, repeat=4):
                machine = bounds.Sieve(2)
                paid = []
                for i, event in enumerate(path):
                    prefix = path[: i + 1]
                    expected = current_output(prefix, actual, 2)
                    needed = None
                    if event is not None and event[1] not in paid:
                        key = event[1]
                        variants = []
                        for fee in range(3):
                            alt = list(actual)
                            alt[key] = fee
                            if all(
                                e is None or e[2] <= alt[e[1]] <= e[3] for e in prefix
                            ):
                                variants.append(current_output(prefix, alt, 2))
                        if len(set(variants)) > 1:
                            needed = key
                    calls = []

                    def quote(k, calls=calls, actual=actual):
                        calls.append(k)
                        return actual[k]

                    answer = machine.step(event, quote)
                    self.assertEqual(answer, (expected, needed))
                    self.assertEqual(calls, [] if needed is None else [needed])
                    paid.extend(calls)

    def test_non_public_rows_restrict_the_next_occurrence(self):
        machine = bounds.Sieve(2)
        self.assertEqual(machine.step((3, 0, 0, 1), self.fail), (None, None))
        self.assertEqual(machine.step(None, self.fail), (None, None))
        self.assertEqual(machine.step((0, 0, 1, 2), self.fail), (1, None))

    def test_future_disclosure_cannot_cancel_an_earlier_deadline(self):
        path = ((2, 0, 0, 1), (0, 0, 1, 1))
        machine = bounds.Sieve(2)
        self.assertEqual(machine.step(path[0], lambda _: 1), (None, 0))
        self.assertEqual(machine.step(path[1], self.fail), (1, None))
        masks, transcript, _, different_now = bounds.least_sets(path, 2, (1, 0))
        self.assertEqual((masks, transcript, different_now), ((1,), (None, 1), 0))

    def test_zero_cap_ties_and_key_change(self):
        machine = bounds.Sieve(0)
        path = ((0, 0, 0, 1), (0, 1, 0, 1), (0, 0, 0, 1), (0, 2, 0, 1))
        self.assertEqual(
            [machine.step(e, (0, 1).__getitem__) for e in path],
            [(0, 0), (None, 1), (0, None), (None, None)],
        )

    def test_bad_bound_or_quote_poison_history(self):
        for fee in (True, -1, 2, "1", None):
            machine = bounds.Sieve(2)
            with self.assertRaises(ValueError):
                machine.step((0, 0, 0, 1), lambda _, fee=fee: fee)
            with self.assertRaises(ValueError):
                machine.step(None, self.fail)
        machine = bounds.Sieve(1)
        machine.step((3, 0, 0, 0), self.fail)
        with self.assertRaises(ValueError):
            machine.step((3, 0, 1, 1), self.fail)
        with self.assertRaises(ValueError):
            machine.step((1, 0, 0, 0), self.fail)

    def test_undetectable_fee_change_needs_a_new_key(self):
        def second(key):
            machine = bounds.Sieve(1)
            machine.step((1, 0, 0, 1), lambda _: 1)
            return machine.step((1, key, 0, 1), lambda _: 0)

        self.assertEqual(
            second(0), (None, None)
        )  # Missed opportunity under stale metadata.
        self.assertEqual(second(1), (1, 1))
