"""Proof by independent enumeration, projected prices, and streaming prefix checks."""

from collections import Counter
from copy import deepcopy
from itertools import combinations, product
from unittest import TestCase

from optional import catch_renew_firstgrant_history as study

src, m, s, w = study.source, study.match, study.stream, study.swap


def item(index, start, width, cost):
    return m.Request(start, start + width, cost, index.to_bytes(2, "big"))


def exhaustive(rows, budget):
    """Brute-force collision and funding without the endpoint recurrence."""
    best = (0, 0)
    for n in range(1, len(rows) + 1):
        for picked in combinations(rows, n):
            ids = [pos for r in picked for pos in range(r.start, r.end)]
            amount = sum(r.cost for r in picked)
            if len(set(ids)) == len(ids) and amount <= budget:
                best = max(best, (n, -amount))
    return best


class Observation(TestCase):
    def test_order_of_coupon(self):
        before, after = src.rule(), src.rule()
        self.assertEqual(src.cost(before, 5000, 4999, 5000, True), 1)
        self.assertEqual(src.cost(after, 5000, 4999, 5000, False), 0)
        self.assertEqual(after["policy"]["gap"]["dearer"], 1)
        self.assertEqual(after["policy"]["gap"]["lostShipping"], 1)
        self.assertEqual(after["policy"]["selected"]["dearer"], 0)

    def test_full_amount_can_be_worse(self):
        r = src.rule()
        self.assertEqual(src.cost(r, 5001, 5000, 5000, False), 1)
        self.assertEqual(r["policy"]["selected"]["missed"], 1)
        self.assertEqual(r["policy"]["gap"]["missed"], 0)

    def test_coupon_by_enumeration(self):
        for before, goods, threshold, q in product(
            [False, True],
            [1, 700, 4299, 4999, 5000, 5001, 5499, 5500, 5699, 5701],
            [5000, 5500],
            [701, 4300, 4999, 5000, 5001, 5500],
        ):
            amount = src.cost(src.rule(), goods, q, threshold, before)
            possible = [
                c
                for c in range(min(goods, 700) + 1)
                if goods
                - c
                + (700 if (goods if before else goods - c) < threshold else 0)
                <= q
            ]
            self.assertEqual(amount, possible[0] if possible else 0)

    def test_next_panel_at_fixed_basket(self):
        prices = [[2500] * 10, [2500, 2499] + [2500] * 7 + [2501]]
        stats = {str(k): src.bucket() for k in m.widths}
        self.assertEqual(src.cohort(prices, 0, True, stats), [[0, 2, 1, 1, 0]])
        self.assertEqual(stats["2"]["reasons"], [0, 1, 0, 0])
        self.assertEqual(stats["2"]["status"]["ready"], 1)
        self.assertEqual(src.cohort([row[:-1] for row in prices], 0, False, stats), [])
        self.assertEqual(stats["2"]["status"]["censored"], 1)

    def test_no_future_price(self):
        for value, state in (
            (src.data.OFF, "off"),
            (0, "unknown"),
            (src.data.GAP, "unknown"),
        ):
            prices = [[2500] * 10, [2500, 2499] + [2500] * 7 + [value]]
            stats = {str(k): src.bucket() for k in m.widths}
            self.assertEqual(src.cohort(prices, 0, True, stats), [])
            self.assertEqual(stats["2"]["status"][state], 1)

    def test_source_consistency(self):
        r = study.frozen()
        store = r["markets"]["wool"]["stores"]["1002"]
        ref = study.prior.frozen()[0]["markets"]["wool"]["stores"]["1002"]
        study.audit(store, ref)
        for field, bad in ((0, -1), (1, 3), (2, 701), (3, False), (4, -1)):
            broken = deepcopy(store)
            first = next(v for v in broken["requests"] if v)[0]
            first[field] = bad
            with self.assertRaises(ValueError):
                study.audit(broken, ref)
        broken = deepcopy(store)
        order = next(v for v in broken["requests"] if v)
        order.append(order[0])
        with self.assertRaises(ValueError):
            study.audit(broken, ref)


class Selection(TestCase):
    def test_exhaustive(self):
        coords = [(0, 4), (0, 2), (2, 2), (2, 8), (4, 2), (8, 4), (10, 10)]
        checked = 0
        for charges in product([1, 3], repeat=len(coords)):
            rows = [
                item(i, x, w, c)
                for i, ((x, w), c) in enumerate(zip(coords, charges, strict=True))
            ]
            dp = m.Optimum(rows)
            for budget in (0, 1, 2, 3, 4, 6, 8, 21):
                result = dp.select(budget)
                self.assertEqual(
                    (len(result), -sum(r.cost for r in result)),
                    exhaustive(rows, budget),
                )
                self.assertEqual(len(result), len(set(result)))
                checked += 1
        self.assertEqual(checked, 1024)

    def test_cheapest_can_lose(self):
        rows = [item(0, 0, 4, 1), item(1, 0, 2, 2), item(2, 2, 2, 2)]
        b = m.Batch(rows).select(4)["methods"]
        self.assertEqual(b["small"]["awards"], 1)
        self.assertEqual(b["optimal"]["awards"], 2)
        self.assertEqual(b["finish"]["awards"], 2)

    def test_early_finish_can_lose(self):
        rows = [item(0, 0, 2, 5), item(1, 2, 2, 2), item(2, 4, 2, 2)]
        b = m.Batch(rows).select(5)["methods"]
        self.assertEqual(b["finish"]["awards"], 1)
        self.assertEqual(b["optimal"]["awards"], 2)

    def test_more_stock_not_always_more_awards(self):
        rows = [item(0, 0, 2, 1), item(1, 0, 4, 5), item(2, 4, 2, 1), item(3, 6, 2, 1)]
        self.assertEqual(len(m.take(rows, 6, 1)), 3)
        self.assertEqual(len(m.take(rows, 6, 2)), 2)

    def test_empty(self):
        for rows, b in (([], 10), ([item(0, 0, 2, 7)], 0)):
            result = m.Batch(rows).select(b)
            self.assertTrue(all(v["awards"] == 0 for v in result["methods"].values()))

    def test_distinct(self):
        one = item(0, 0, 2, 2)
        two = item(1, 1, 4, 1)
        for broken in ([one, one], [one, item(0, 4, 2, 2)]):
            with self.assertRaises(ValueError):
                m.Batch(broken)
        with self.assertRaises(ValueError):
            m.audit([one, two], {one, two}, 3, 1)
        with self.assertRaises(ValueError):
            m.audit([one, two], {one, two}, 2, 2)
        with self.assertRaises(ValueError):
            m.Batch([one, two]).select(3, 2)
        self.assertEqual(m.audit([one, two], {one, two}, 3, 2)["units"], 6)

    def test_shapes(self):
        for start, width, cost in (
            (0, 1, 3),
            (-1, 2, 1),
            (0, 4, 0),
            (1, 8, 701),
            (0, 10, True),
        ):
            with self.assertRaises(ValueError):
                item(1, start, width, cost)

    def test_rewiring(self):
        rows = [item(i, i % 10, 2 * (1 + i % 2), 1) for i in range(26)]
        changed = w.rewire(rows, "sample")
        self.assertEqual(changed, w.rewire(rows, "sample"))
        self.assertEqual([r.width for r in changed], [r.width for r in rows])
        self.assertEqual(
            Counter(j for r in rows for j in r.items),
            Counter(j for r in changed for j in r.items),
        )
        self.assertTrue(
            any(tuple(r.items) != z.items for r, z in zip(rows, changed, strict=True))
        )

    def test_exchange_protects_number_and_spend(self):
        rows = [item(0, 0, 2, 1), item(1, 10, 2, 1), item(2, 0, 10, 1)]
        result = w.exchange(rows, rows[:2], 2, False)
        self.assertEqual(
            (result["awards"], result["face"], result["widths"]), (2, 2, [1, 0, 0, 1])
        )

    def test_exchange_spare_capacity(self):
        rows = [item(0, 0, 2, 1), item(1, 10, 2, 1), item(2, 0, 10, 3)]
        for slack, limit, changes in ((False, 4, 0), (True, 3, 0), (True, 4, 1)):
            self.assertEqual(
                w.exchange(rows, rows[:2], limit, slack)["trades"], changes
            )

    def test_exchange_multiple_conflicts(self):
        rows = [item(0, 0, 2, 1), item(1, 4, 2, 1), item(2, 0, 10, 1)]
        self.assertEqual(w.exchange(rows, rows[:2], 2, True)["trades"], 0)


class Online(TestCase):
    def test_causal(self):
        rows = [item(i, 2 * (i % 13), 2, 1 + i % 7) for i in range(69)]
        for size in (1, 4, 16, 64):
            all_rows = list(s.stream(rows, size))
            for cutoff in range(len(rows) + 1):
                closed = cutoff // size * size
                partial = list(s.stream(rows[:cutoff], size))
                self.assertEqual(partial[:closed], all_rows[:closed])

    def test_no_overspend(self):
        rows = [item(i, 2 * i, 2, 1 + i % 4) for i in range(33)]
        for size in (1, 4, 16, 64):
            result = list(s.stream(rows, size))
            for cut in range(size, len(rows) + size, size):
                self.assertLessEqual(
                    sum(r.cost for r, k, _ in result[:cut] if k == "grant"),
                    sum(r.cost for r in rows[:cut]) // 4,
                )
            self.assertTrue(all(d < s.FRESH for _, k, d in result if k == "grant"))

    def test_horizon(self):
        rows = [item(i, 2 * i, 2, 1) for i in range(64)]
        b = list(s.stream(rows, 64))
        self.assertEqual(sum(k == "late" for _, k, d in b), 48)
        self.assertTrue(all((d >= 2000) == (k == "late") for _, k, d in b))
        self.assertEqual(b[47][2], 2000)
        self.assertEqual(b[48][2], 1875)

    def test_update_after_decision(self):
        prior = Counter()
        rows = [item(i, 2 * i, 2, 300) for i in range(20)]
        first = s.compare(rows, prior)
        second = s.compare(rows, prior)
        self.assertEqual(first["startup"], 1)
        self.assertEqual(first["decisions"]["learned"]["awards"], 0)
        self.assertEqual(second["decisions"]["learned"]["awards"], 5)
        self.assertEqual(prior, Counter({300: 40}))

    def test_training_threshold(self):
        for seed in ([], [1], [1, 4], [3, 6, 4, 5], [700] * 3, [700] * 4):
            threshold = s.learn(Counter(seed))
            if not seed:
                self.assertEqual(threshold, 175)
                continue
            expected = max(
                [
                    p
                    for i, p in enumerate(sorted(seed), 1)
                    if sum(sorted(seed)[:i]) * 4 <= sum(seed)
                ],
                default=0,
            )
            self.assertEqual(threshold, expected)


class Deadline(TestCase):
    def test_first_timer(self):
        events = [
            (t, item(i, 2 * i, 2, 1)) for i, t in enumerate([0, 29, 1899, 1900, 1901])
        ]
        windows = list(study.deadline.windows(events, 64, 1899))
        self.assertEqual([(t, len(q)) for t, q in windows], [(1899, 3), (3799, 2)])

    def test_size_first(self):
        events = [(i * 125, item(i, 2 * i, 2, 1)) for i in range(18)]
        windows = list(study.deadline.windows(events, 16, 1899))
        self.assertEqual([(t, len(q)) for t, q in windows], [(1875, 16), (3899, 2)])

    def test_one_millisecond(self):
        events = [(0, item(0, 0, 2, 1)), (1200, item(1, 2, 2, 3))]
        self.assertEqual(study.deadline.assess(events, 64, 1899)["awards"], 1)
        self.assertEqual(study.deadline.assess(events, 64, 1900)["awards"], 0)

    def test_no_future_call(self):
        events = [
            (t, item(i, 2 * i, 2, 1))
            for i, t in enumerate(study.deadline.clock(220, "bursts", 0))
        ]
        groups = list(study.deadline.windows(events, 64, 1899))
        for idx in range(1, len(events)):
            partial = list(study.deadline.windows(events[:idx], 64, 1899))
            self.assertEqual(
                [q for q in partial if q[0] < events[idx][0]],
                [q for q in groups if q[0] < events[idx][0]],
            )
