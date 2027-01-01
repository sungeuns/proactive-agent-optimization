"""Causal catalog scheduling from a fixed public stream and private caps."""

import random
import unittest
from itertools import product

from tools import lantern_latch_pulse_pace_hint as hint
from tools.lantern_latch_pulse_pace import Quota, Router

MODES = ("bell", "items", "band", "range")


def frames(mode, initial, updates, start=0):
    before = initial
    for step, current in enumerate(updates, start + 1):
        yield (
            step,
            [
                hint.encode(mode, step, first, old, new)
                for first, old, new in zip(initial, before, current, strict=True)
            ],
        )
        before = current


def state(quota):
    return quota.step, quota.left, tuple(quota.used)


class ReadQuotas(unittest.TestCase):
    def test_every_short_schedule_fixed_first_and_one_read_per_span(self):
        for horizon in range(1, 8):
            ticks = list(range(1, horizon + 1))
            for limit in ticks:
                clock = tuple(ticks[-limit:])
                for bits in product((0, 1), repeat=horizon):
                    # Three catalogs, including one with no useful signal.
                    rows = [(flag, 2 * (1 - flag), 0) for flag in bits]
                    for rule in ("clock", "first", "spread"):
                        if rule == "spread" and horizon % limit:
                            continue
                        quota = Quota(
                            3, horizon, limit, rule, clock if rule == "clock" else ()
                        )
                        chosen = [[], [], []]
                        for t, hits in enumerate(rows, 1):
                            decision = quota.take(t, hits)
                            self.assertEqual(decision, sorted(set(decision)))
                            for i in decision:
                                chosen[i].append(t)
                            self.assertEqual(quota.left + sum(quota.used), 3 * limit)
                        self.assertEqual(state(quota), (horizon, 0, (limit,) * 3))
                        for i, reads in enumerate(chosen):
                            signals = [t for t in ticks if rows[t - 1][i]]
                            if rule == "clock":
                                expected = list(clock)
                            elif rule == "first":
                                # Earliest hits take precedence. Unused reads go
                                # to the latest silent ticks.
                                silent = [
                                    t for t in reversed(ticks) if t not in signals
                                ]
                                expected = sorted((signals + silent)[:limit])
                            else:
                                span = horizon // limit
                                expected = [
                                    min(
                                        (t for t in signals if end - span < t <= end),
                                        default=end,
                                    )
                                    for end in range(span, horizon + 1, span)
                                ]
                            self.assertEqual(reads, expected)

    def test_competition_prefers_more_hits_then_fewer_reads_then_lower_index(self):
        # One member may spend multiple reads before another sees its first hit.
        for hits, winner in (
            ([3, 1, 0], 0),
            ([3, 3, 0], 1),
            ([0, 1, 1], 1),
        ):
            quota = Quota(3, 5, 1, "pool")
            self.assertEqual(quota.take(1, [1, 0, 0]), [0])
            self.assertEqual(quota.take(2, [2, 0, 0]), [0])
            self.assertEqual(quota.take(3, hits), [winner])
            self.assertEqual(quota.left, 0)
            self.assertEqual(quota.take(4, [2000] * 3), [])
            self.assertEqual(quota.take(5, [0, 0, 1]), [])
        silent = Quota(2, 2, 1, "pool")
        self.assertEqual(silent.take(1, [0, 0]), [])
        self.assertEqual(silent.take(2, [0, 0]), [])
        self.assertEqual(silent.left, 2)

    def test_invalid_configuration_and_batch_do_not_advance(self):
        for args in (
            (0, 5, 1, "pool"),
            (33, 5, 1, "pool"),
            (True, 5, 1, "first"),
            (2, 10001, 2, "first"),
            (2, 2, 3, "first"),
            (1, 2, False, "pool"),
            (2, 6, 0, "pool"),
            (2, 6, 4, "spread"),
            (1, 2, 1, "unknown"),
            (1, 4, 2, "clock", (1, 1)),
            (1, 4, 2, "clock", (0, 3)),
            (1, 4, 2, "clock", (2, 5)),
            (1, 4, 2, "clock", (1,)),
            (1, 4, 2, "clock", [1, 2]),
            (1, 4, 2, "clock", (True, 2)),
            (1, 2, 1, "first", (1,)),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                Quota(*args)
        quota = Quota(2, 2, 2, "pool")
        for hits in ([1], [1, 1, 1], [1, True], [1, -1], [1, 2001], [1, 1.0], None):
            with self.assertRaises(ValueError):
                quota.take(1, hits)
            self.assertEqual(state(quota), (0, 4, (0, 0)))
        for bad in (True, 0, 1.0, 2):
            with self.assertRaises(ValueError):
                quota.take(bad, [1, 1])
        self.assertEqual(quota.take(1, (1, 2000)), [0, 1])
        self.assertEqual(quota.take(2, (1, 0)), [0])
        for bad in (1, 2, 3):
            with self.assertRaises(ValueError):
                quota.take(bad, [1, 1])
            self.assertEqual(state(quota), (2, 1, (2, 1)))


class PrivateRouter(unittest.TestCase):
    def test_shared_public_body_different_private_budgets(self):
        initial = [[120, 120, 120]]
        body = hint.encode("range", 8, initial[0], [110, 110, 110], [100, 100, 110])
        for caps, selected in (
            ([100, 109, None], [0]),
            ([99, 110, None], []),
            ([None, None, 105], []),
        ):
            router = Router(initial, [caps], "range", 2, 1, "pool", start=7)
            self.assertEqual(router.receive(8, [body]), selected)
            self.assertEqual(router.quota.left, 1 - len(selected))
        original = [[100, None]]
        prices = [[120, 120]]
        router = Router(prices, original, "band", 1, 1, "pool")
        body = hint.encode("band", 1, prices[0], [102, 100], [100, 100])
        prices[0][0] = 2
        original[0][0] = 15
        self.assertEqual(router.receive(1, [body]), [0])
        self.assertEqual(router.initial, ((120, 120),))

    def test_signal_precision_and_one_charge_per_selected_catalog(self):
        initial = [[120, 120]] * 4
        before = [[120, 120], [70, 120], [99, 120], [110, 110]]
        after = [[120, 100], [60, 120], [96, 120], [99, 99]]
        caps = [[100, None], [100, None], [99, None], [100, 100]]
        for mode, wanted in (
            ("bell", [0, 1, 2, 3]),
            ("items", [1, 2, 3]),
            ("band", [2, 3]),
            ("range", [3]),
        ):
            router = Router(initial, caps, mode, 1, 1, "pool", start=1)
            stream = frames(mode, initial, [before, after])
            # The preparatory prices above are used as the previous public
            # observation. Only the second tick participates in the quota.
            next(stream)
            _, payload = next(stream)
            self.assertEqual(router.receive(2, payload), wanted)
            self.assertEqual(sum(router.quota.used), len(wanted))

    def test_pool_priority_uses_crossing_count_not_number_of_declines(self):
        initial = [[150, 150, 150]] * 3
        router = Router(initial, [[100] * 3] * 3, "range", 3, 1, "pool")
        # One credit remains when all three catalogs drop. Catalog zero
        # has three declines but only one crosses a watched cap.
        updates = [
            [[100, 100, 100], [150, 150, 150], [100, 150, 150]],
            [[150, 150, 150], [150, 150, 150], [150, 150, 150]],
            [[90, 120, 120], [99, 100, 150], [99, 150, 150]],
        ]
        selected = [router.receive(t, b) for t, b in frames("range", initial, updates)]
        self.assertEqual(selected, [[0, 2], [], [1]])
        self.assertEqual(state(router.quota), (3, 0, (1, 1, 1)))

    def test_random_exact_matches_with_no_competition(self):
        rng = random.Random(402)
        initial = [[rng.randint(50, 150) for _ in range(7)] for _ in range(8)]
        caps = [[None, *[rng.randint(60, 140) for _ in range(6)]] for _ in initial]
        updates = [
            [[rng.randint(50, 150) for _ in row] for row in initial] for _ in range(50)
        ]
        router = Router(initial, caps, "range", 50, 50, "pool", start=123)
        before = initial
        for (step, bodies), now in zip(
            frames("range", initial, updates, 123), updates, strict=True
        ):
            expected = [
                i
                for i, row in enumerate(caps)
                if any(
                    cap is not None and now[i][j] <= cap < before[i][j]
                    for j, cap in enumerate(row)
                )
            ]
            self.assertEqual(router.receive(step, bodies), expected)
            before = now

    def test_prefix_invariant_to_unseen_suffix_prices(self):
        initial = [[105, 105], [101, 102]]
        prefix = [[[110, 90], [90, 120]], [[99, 91], [90, 115]], [[98, 94], [101, 119]]]

        def schedule(mode, rule, suffix):
            clock = (2, 5) if rule == "clock" else ()
            router = Router(
                initial,
                [[100, 100], [90, None]],
                mode,
                6,
                2,
                rule,
                start=20,
                clock=clock,
            )
            result = []
            for step, raw in frames(mode, initial, prefix + suffix, 20):
                result.append((router.receive(step, raw), state(router.quota)))
            return result

        for mode, rule in product(MODES, ("clock", "first", "spread", "pool")):
            high = schedule(mode, rule, [[[200, 200], [200, 200]]] * 3)
            low = schedule(mode, rule, [[[50, 50], [50, 50]]] * 3)
            self.assertEqual(high[:3], low[:3])
            if rule == "clock":
                self.assertEqual(
                    [step for step, (read, _) in enumerate(low, 1) if read], [2, 5]
                )

    def test_duplicate_skipped_malformed_and_withdrawn(self):
        for mode in MODES:
            router = Router(
                [[110], [110]], [[100], [100]], mode, 4, 2, "first", start=25
            )
            first = hint.encode(mode, 26, [110], [110], [99])
            second = hint.encode(mode, 27, [110], [110], [99])
            for step, bodies in (
                (25, [b"", b""]),
                (27, [b"", b""]),
                (26, [first]),
                (26, [first, second]),
                (26, [first, b"bad"]),
                (26, [first, None]),
                (26.0, [first, first]),
            ):
                with self.assertRaises(ValueError):
                    router.receive(step, bodies)
                self.assertEqual(state(router.quota), (0, 4, (0, 0)))
            self.assertEqual(router.receive(26, (first, first)), [0, 1])
            for step, bodies in (
                (26, [first, first]),
                (27, [first, second]),
                (28, [b"", b""]),
            ):
                with self.assertRaises(ValueError):
                    router.receive(step, bodies)
                self.assertEqual(state(router.quota), (1, 2, (1, 1)))
            router.withdraw()
            router.withdraw()
            self.assertTrue(router.closed)
            self.assertEqual(router.caps, ())
            with self.assertRaises(ValueError):
                router.receive(27, [second, second])
            self.assertEqual(state(router.quota), (1, 2, (1, 1)))

    def test_reject_invalid_enrollment_and_maximum_absolute_step(self):
        for initial, caps in (
            ([], []),
            ([[1]], [[None]]),
            ([[1]], [[True]]),
            ([[1]], [[0]]),
            ([[1]], [[1, 2]]),
            ([[1], [1]], [[1]]),
            ([[True]], [[1]]),
            ([[1], [2]], [[1], [None]]),
            ([[1] * 2001], [[2] * 2001]),
        ):
            with self.assertRaises(ValueError):
                Router(initial, caps, "items", 1, 1, "first")
        for start in (True, 1.0, -1, 10**12 - 1, 10**12):
            with self.assertRaises(ValueError):
                Router([[2]], [[1]], "range", 1, 1, "first", start=start)
        end = 10**12 - 1
        router = Router([[2]], [[1]], "range", 1, 1, "pool", start=end - 1)
        self.assertEqual(
            router.receive(end, [hint.encode("range", end, [2], [2], [1])]), [0]
        )
