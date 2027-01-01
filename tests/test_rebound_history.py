"""Check chronological emission against thresholds and raw omitted windows."""

import itertools
import unittest
from copy import deepcopy
from fractions import Fraction

from optional import rebound_history as r


class ReboundHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = r.load()
        cls.often = r.totals(cls.data, "often")
        cls.daily = r.totals(cls.data, "ten")

    def test_all_price_ties_and_missing_observations(self):
        # For every private cap preserve its earliest k qualifying observations.
        for values in itertools.product((0, 1, 2, 3), repeat=5):
            ledger = list(r.rank((t, x) for t, x in enumerate(values) if x))
            due = [
                [t for t, x in enumerate(values) if 0 < x <= cap] for cap in (1, 2, 3)
            ]
            for k in r.D:
                want = {t for slots in due for t in slots[:k]}
                got = {t for t, _, rank in ledger if rank <= k}
                self.assertEqual(got, want)
            for b, emitted in r.bursts(ledger).items():
                want = set()
                for slots in due:
                    for start, length in itertools.product(
                        range(len(values)), range(b + 1)
                    ):
                        for t in slots:
                            if not start <= t < start + length:
                                want.add(t)
                                break
                self.assertEqual(set(emitted), want)

    def test_rank_is_clipped_at_six(self):
        vals = [3, 3, 3, 3, 3, 3, 3, 2, 1, 2, 1, 1, 1, 1, 1]
        self.assertEqual(
            [x[2] for x in r.rank(enumerate(vals))],
            [1, 2, 3, 4, 5, 6, 6, 1, 1, 3, 2, 3, 4, 5, 6],
        )

    def test_blackouts_and_reconnecting_to_missing_slots(self):
        for values in itertools.product((0, 1, 2), repeat=4):
            for phase, stride in [(0, 1), (0, 2), (1, 2)]:
                scheduled = list(range(phase, len(values), stride))
                ledger = list(r.rank((t, values[t]) for t in scheduled if values[t]))
                due = [t for t in scheduled if values[t] == 1]
                out = r.labels()
                r.compare(
                    out,
                    [row for row in ledger if row[1] == 1],
                    phase,
                    stride,
                    len(values),
                )
                for b in r.B:
                    stats = out["blackout"][str(b)]
                    blocked = later = pulls = now = ever = 0
                    for start in range(len(values)):
                        gone = range(start, start + b)
                        first = min(due, default=len(values))
                        lost = [t for t in scheduled if t in gone and t <= first]
                        online = [t for t in scheduled if t >= start + b]
                        if online and lost:
                            pulls += 1
                        if not due or first not in gone:
                            continue
                        blocked += 1
                        available = sorted(set(due) & set(online))
                        if not available:
                            continue
                        later += 1
                        # With a fixed eligible value of 1 the first was the
                        # only record low. A pull must find it upon return.
                        if online[0] == available[0]:
                            now += 1
                            ever += 1
                    self.assertEqual(
                        [stats[k] for k in ("blocked", "later", "pulls")],
                        [blocked, later, pulls],
                    )
                    self.assertEqual(stats["policies"]["pull"], [now, ever])
                    self.assertEqual(stats["policies"]["burst"], [later, later])

    def test_registration_totals_and_followups(self):
        self.assertEqual(
            r.PIN, "5b51055d73c3f0b16c7cc3c25c59ae6853765139b67285447b62d65c754059f0"
        )
        for row, hit, repeat, later, attempts, known in [
            (
                self.often,
                1300,
                1251,
                100,
                [18699, 36753, 54116, 70807, 86812, 351376],
                66888,
            ),
            (
                self.daily,
                1133,
                959,
                85,
                [16673, 31218, 43774, 53957, 62379, 88328],
                60852,
            ),
        ]:
            self.assertEqual(
                (row["stats"]["pairs"], row["stats"]["hits"], row["seller"]),
                (8697, hit, 48),
            )
            cells = row["depth"]
            self.assertEqual([cells[str(k)]["attempts"] for k in r.D], attempts)
            self.assertEqual(cells["1"]["skips"][0][2], later)
            self.assertEqual(cells["2"]["skips"][0], [repeat] * 3)
            self.assertEqual(r.cost(row, attempts[1], hit), known)
            for c in cells.values():
                self.assertEqual(r.independent(c, 0), (hit, hit))
                self.assertEqual(r.independent(c, 1), (0, 0))
                self.assertEqual(
                    r.independent(c, Fraction(1, 10))[0], Fraction(9 * hit, 10)
                )
        self.assertEqual(
            round(
                float(r.independent(self.often["depth"]["2"], Fraction(1, 10))[1]), 2
            ),
            1283.57,
        )

    def test_clock_cohorts_and_costs(self):
        h = self.often["blackout"]["4"]
        self.assertEqual(
            [h[k] for k in ("blocked", "later", "pulls", "attempts")],
            [5187, 4935, 524579, 72340],
        )
        for k, count, expected in [
            ("1", 389, 48622),
            ("2", 2204, 66756),
            ("pull", 3589, 56478),
            ("burst", 4935, 102464),
            ("5", 4935, 116936),
        ]:
            first, ever, requests = r.disruption(self.often, 4, k)
            self.assertEqual(first * 68, 1300 * 68 - 5187)
            self.assertEqual((ever - first) * 68, count)
            self.assertEqual(round(requests), expected)

    def test_existing_observations_pin_delivery_cost(self):
        d = deepcopy(self.data)
        d["months"][r.MONTHS[0]]["often"]["depth"]["2"]["attempts"] += 1
        with self.assertRaises(ValueError):
            r.check(d)
