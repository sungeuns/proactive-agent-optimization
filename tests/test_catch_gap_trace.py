"""Independent enumeration for missed-sale scheduling and evidence checks."""

import json
import unittest
from copy import deepcopy
from itertools import combinations, product

from optional import catch_gap_trace as t


class Observations(unittest.TestCase):
    def test_threshold_initial_price_reentry_and_zero(self):
        prices = [80, 79, 81, 80, 0, 80, 80, 90, 0, 85, 70]
        rows = [(n, p, 100) for n, p in enumerate(prices)]
        self.assertEqual(
            list(t.intervals(rows)), [(3, 4), (5, 7), (10, 10 + 2 * t.STEP)]
        )

    def test_inclusive_visit_exclusive_deadline(self):
        self.assertEqual(t.event(0, 1, t.STEP, 8)[:2], (0, 0))
        self.assertEqual(t.event(0, t.STEP, 3 * t.STEP, 8)[:2], (3, 1))
        self.assertEqual(t.event(0, t.WIDTH, t.WIDTH + 1, 8)[:2], (128, 128))
        with self.assertRaises(ValueError):
            t.event(0, 0, 1, 8)
        with self.assertRaises(ValueError):
            t.event(0, 1, 2 + 2 * t.STEP, 8)

    def test_compare_every_slot_with_explicit_utc_seconds(self):
        for start in range(1, t.WIDTH + 1, 509):
            for duration in (1, t.STEP - 1, t.STEP, t.STEP + 1, 2 * t.STEP):
                mask, first, _, _ = t.event(0, start, start + duration, 8)
                expected = [
                    n for n in range(8) if start <= (n + 1) * t.STEP < start + duration
                ]
                self.assertEqual(mask, sum(1 << n for n in expected))
                self.assertEqual(
                    first,
                    sum(1 << n for n in expected if (n + 1) * t.STEP - start < t.STEP),
                )

    def test_future_registrations_are_not_used(self):
        c = t.WIDTH
        active = [
            (0, 0, [(0, 1, 8), (2, 3, 8), (4, 5, 8), (c + 1, c + 2, 8)]),
            (0, 1, [(3, 5, 8), (c + 5, c + 6, 8)]),
        ]
        records = t.partition(active, 0, 2)
        self.assertEqual([len(records[i, 0]) for i in range(2)], [1, 2])

    def test_price_waves_shared_but_apps_have_independent_bits(self):
        table = {str(i): [(0, 100, 100), (10, 80, 100)] for i in range(100)}
        _, active = t.book(table)
        flags = [r[2][0][2] for r in active]
        self.assertEqual(len({f & 16 for f in flags}), 1)
        self.assertEqual({f & 6 for f in flags}, {0, 4, 6})
        self.assertTrue(all(f & 8 and not f & 1 for f in flags))

    def test_peak_membership_utc_is_half_open(self):
        for delta, offpeak in ((-1, True), (0, False), (86399, False), (86400, True)):
            a = t.PEAK + delta
            self.assertEqual(t.event(a - 1, a, a + 1, 8)[-1], offpeak)


class Scheduling(unittest.TestCase):
    def test_gap_two_leaves_no_choice(self):
        self.assertEqual(t.CAP2, ((2, 5),))
        self.assertEqual(len(t.CAP3), 10)

    def test_compare_all_pairs_to_set_search(self):
        pairs = list(combinations(range(8), 2))
        short = [()] + [(n,) for n in range(8)] + pairs

        def gap(p):
            a, b = p
            g = [a, b - 1 - a, 7 - b]
            return max(g), sum(v**2 for v in g), p

        for a, b, c in product(range(8), repeat=3):
            windows = [{a}, {b, min(b + 1, 7)}, {c, min(c + 1, 7)}]
            masks = [
                sum(1 << j for j, x in enumerate(windows) if i in x) for i in range(8)
            ]
            starts = [
                sum(1 << j for j, x in enumerate(windows) if i == min(x))
                for i in range(8)
            ]
            p = t.policies(t.unions(masks), t.unions(starts), 3, (0, 7))
            rank = {s: sum(bool(x.intersection(s)) for x in windows[:2]) for s in short}
            first = {s: sum(min(x) in s for x in windows[:2]) for s in pairs}
            self.assertEqual(p["prior"], (0, 7))
            best = max(short, key=rank.get)
            self.assertEqual(p["only"], best)
            self.assertEqual(
                p["keep"], min((s for s in pairs if set(s).issuperset(best)), key=gap)
            )
            self.assertEqual(
                p["fill"], min(pairs, key=lambda s, r=rank: (-r[s], gap(s)))
            )
            self.assertEqual(
                p["early"],
                min(pairs, key=lambda s, r=rank, f=first: (-r[s], -f[s], gap(s))),
            )
            self.assertEqual(
                p["gap3"],
                min(
                    (s for s in pairs if gap(s)[0] <= 3),
                    key=lambda s, r=rank: (-r[s], gap(s)),
                ),
            )

    def test_no_event_blocks_have_cost(self):
        data = t.calendar({1: [0]}, [(1, 0, [(1, 2 * t.STEP, 8)])], 0, 2)
        self.assertEqual(data["empty"], 1)
        self.assertEqual(data["app_blocks"], 2)
        self.assertEqual(data["methods"]["none"]["only"]["visits"], 0)
        self.assertEqual(data["methods"]["full"]["only"]["visits"], 1)
        self.assertEqual(data["methods"]["none"]["early"]["visits"], 4)
        self.assertEqual(data["methods"]["none"]["gap2"]["unknown"], 0)

    def test_tie_can_lose_first_visit(self):
        raw = [(48, 16, 8, True)]
        m, o, k, _ = t.sets(raw)
        p = t.policies(t.unions(m), t.unions(o), k[3], (0, 1))
        self.assertEqual(p["fill"], (2, 5))
        self.assertIn(4, p["early"])
        self.assertIn(4, p["keep"])
        self.assertEqual(p["only"], (4,))


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = t.verify(json.loads(t.FILE.read_bytes()))

    def test_precommitted_denominator(self):
        d = self.doc["frames"]["0"]
        self.assertEqual(d["totals"]["half"]["items"], 152607)
        self.assertEqual(d["totals"]["half"]["known"], 76447)
        self.assertEqual(d["totals"]["half"]["offpeak"], 53151)
        self.assertEqual(d["totals"]["half"]["unreachable"], 1)
        self.assertEqual((d["schedules"], d["app_blocks"]), (32768, 2874006))
        self.assertEqual(d["methods"]["half"]["fill"]["hits"], 143475)
        self.assertEqual(d["methods"]["half"]["early"]["opening"], 138126)

    def test_reject_changed_results(self):
        for label, key, value in (
            ("early", "visits", 1),
            ("only", "hits", 0),
            ("keep", "opening", 0),
            ("gap3", "unknown", 2),
            ("fill", "hits", 0),
            ("gap2", "visits", True),
            ("prior", "offpeak", 0),
        ):
            data = deepcopy(self.doc)
            data["frames"]["0"]["methods"]["half"][label][key] = value
            with self.assertRaises(ValueError):
                t.verify(data)

    def test_tie_sensitivity_all_offsets(self):
        for f in self.doc["frames"].values():
            p = f["methods"]["half"]
            self.assertGreater(p["early"]["opening"], p["fill"]["opening"])
            self.assertGreaterEqual(p["keep"]["opening"], p["only"]["opening"])
            self.assertGreaterEqual(p["keep"]["unknown"], p["only"]["unknown"])
