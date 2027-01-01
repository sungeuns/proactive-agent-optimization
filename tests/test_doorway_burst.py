"""Conservation checks for prefix budgets and independent uniform-arrival comparisons."""

import unittest
from random import Random

from optional import doorway_burst as m


class Burst(unittest.TestCase):
    def test_archive_with_held_controls_and_fixed_totals(self):
        data = m.load()
        all_rows = m.totals(data)
        large = m.totals(data, "larger")
        self.assertEqual(
            large["base"],
            {
                "buyers": 35,
                "pairs": 1032,
                "first": 169,
                "opening": 0,
                "read_miss": 72,
                "failed": 30,
                "delayed": 29,
                "competing": 20,
                "ceiling": 82,
                "max_collision": 14,
            },
        )
        for group, expected in (
            (all_rows, (916, 1119, 1178, 1185, 1192)),
            (large, (18, 38, 57, 64, 71)),
        ):
            self.assertEqual(
                tuple(
                    group["modes"][k]["exact"]
                    for k in ("one", "burst4", "burst8", "fresh8", "busy8")
                ),
                expected,
            )
            for k in m.LIMITS:
                for cap in (10, 16, 20):
                    self.assertLessEqual(
                        group["modes"][f"cap{cap}_{k}"]["carts"],
                        cap * group["base"]["buyers"],
                    )
        self.assertEqual(
            [
                large["modes"][name]["exact"]
                for name in ("one", "flat2", "flat3", "flat4", "flat8", "flat16")
            ],
            [18, 42, 69, 85, 108, 110],
        )
        selected = all_rows["modes"]["busy8"]
        self.assertEqual(
            tuple(
                selected[k]
                for k in ("total", "reads", "carts", "more", "extra", "less", "saved")
            ),
            (316703, 309245, 7458, 34, 46, 34, 354),
        )
        # Averaging over months would mask adverse month-level outcomes.
        months = [
            rows["larger"]["modes"]["busy8"]["exact"]
            for rows in data["months"].values()
        ]
        self.assertEqual(months, [67, 2, 2, 0])
        data["months"]["2019-Nov"]["larger"]["base"]["delayed"] += 1
        with self.assertRaises(ValueError):
            m.check(data)

    def test_freight_uncertainty_is_limited_only_on_requested_scope(self):
        uncertain = (1450, 1450, (1, True), 1450)
        normal = (1200, 1200, (1, True), 1450)
        paths = [[None] * 4 + [uncertain] * 5 for _ in range(3)]
        paths.append([None] * 4 + [normal] * 5)
        daily = m.replay(paths, [1500] * 4, m.MODES["daily8"])
        self.assertEqual(daily.found, [4, 8, None, 4])
        unrestricted = m.replay(paths, [1500] * 4, m.MODES["busy8"])
        self.assertEqual(unrestricted.found, [4, 4, 4, 4])
        with self.assertRaises(ValueError):
            m.replay(paths, [1500] * 4, m.Rule(daily_above=16))

    def test_no_advance_or_cross_owner_credit(self):
        row = (1000, 1350, (0, True), 1350)
        path = [[None] * 3 + [row] * 5 for _ in range(9)]
        for capacity, wanted in (
            (1, [0, 0, 0, 1, 1, 1, 1, 1]),
            (4, [0, 0, 0, 4, 1, 1, 1, 1]),
            (8, [0, 0, 0, 4, 1, 1, 1, 1]),
        ):
            ledger = []
            trace = m.replay(path, [1350] * 9, m.Rule(capacity), ledger)
            self.assertEqual([len(charges) for _, charges in ledger], wanted)
            self.assertEqual(trace.carts, sum(wanted))
        opening = m.replay([[row]] * 9, [1350] * 9, m.Rule(8))
        self.assertEqual(opening.carts, 1)
        limited = m.replay(path, [1350] * 9, m.Rule(8, cap=3))
        self.assertEqual((limited.carts, limited.reads), (3, 4))

    def test_repeated_failed_quote_and_same_tick_collision(self):
        fail = (1400, 1400, (1, True), 1650)
        good = (1400, 1400, (1, True), 1400)
        # Tick zero spends the slot on a failed quote. Tick one checks a delayed
        # candidate. Tick two checks one of two simultaneous arrivals.
        paths = [
            [fail] * 3,
            [good] * 3,
            [None, good, None],
            [None, None, good],
            [None, None, good],
        ]
        log = []
        result = m.replay(paths, [1500] * 5, m.Rule(), log)
        self.assertEqual(result.found, [None, 1, None, 2, None])
        causes = m.diagnose(log, result, [None, 0, 1, 2, 2])
        self.assertEqual(
            causes,
            {
                "read_miss": 0,
                "failed": 1,
                "delayed": 1,
                "competing": 1,
                "ceiling": 3,
                "max_collision": 2,
            },
        )
        many = [[None] for _ in range(16)] + [[good]]
        log = []
        missed = m.replay(many, [1500] * 17, m.Rule(), log)
        self.assertEqual(m.diagnose(log, missed, [None] * 16 + [0])["read_miss"], 1)

    def test_no_uncharged_fee_used_to_choose_a_candidate(self):
        a = (1400, 1400, (1, True), 1400)
        b = (1400, 1400, (1, True), 1650)
        paths = [[a, None], [a, a], [None, a]]
        fifo = m.replay(paths, [1500] * 3, m.Rule())
        self.assertEqual(fifo.found, [0, 1, None])
        for hidden in (a, b):
            log = []
            trial = m.replay(
                [[a, None], [hidden, hidden], [None, a]],
                [1500] * 3,
                m.Rule(fresh=True),
                log,
            )
            self.assertEqual(trial.found, [0, None, 1])
            self.assertEqual([row[1] for row in log], [[0], [2]])
        # Guard declines an unknown promotion even when the undisclosed charge is zero.
        guarded = m.replay([[a]], [1500], m.Rule(4, fresh=True, guard=True))
        self.assertEqual((guarded.found, guarded.carts), ([None], 0))

    def test_flat_limits_reproduce_previous_scheduler(self):
        rng = Random(61)
        for n in (1, 4, 14, 17, 53):
            slots = [
                {i: rng.choice((0, 0, 800, 1150, 1250, 1900, 2001)) for i in range(n)}
                for _ in range(68)
            ]
            paths = list(m.prior.catalog(slots, range(n), set(range(0, n, 3))).values())
            caps = [rng.randint(1050, 1600) for _ in range(n)]
            for k in (1, 2, 3, 4, 8, 16):
                earlier = m.prior.walk(paths, caps, 1, k, 0, False)
                new = m.replay(paths, caps, m.Rule(k, k, cap=k * 68))
                self.assertEqual((new.found, new.reads, 0, new.carts), earlier)
            for name, rule in m.MODES.items():
                ledger = []
                trace = m.replay(paths, caps, rule, ledger)
                balance = 0
                used = 0
                for t, (watched, charged) in enumerate(ledger, 1):
                    self.assertLessEqual(len(watched), rule.width)
                    self.assertEqual(len(charged), len(set(charged)))
                    self.assertTrue(set(charged) <= set(watched))
                    balance = min(rule.capacity, balance + rule.refill) - len(charged)
                    used += len(charged)
                    self.assertGreaterEqual(balance, 0, name)
                    self.assertLessEqual(used, min(rule.cap, rule.refill * t), name)
                self.assertEqual(used, trace.carts)


if __name__ == "__main__":
    unittest.main()
