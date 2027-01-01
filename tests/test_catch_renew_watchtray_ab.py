"""Counterexamples and independent short-path tests of serialized drop evidence."""

import itertools
import unittest

from optional import catch_renew_watchtray_ab as m


class TestPackets(unittest.TestCase):
    def test_newer_obstruction_wins(self):
        old = (1, 120, 0, 0)
        for previous, want in (
            ((115, -1, 150), True),
            ((-1, 115, 150), False),
            ((0, 115), False),
        ):
            data = m.pack(5, 80, (), previous)
            head, known = m.unpack("compressed", data[5])
            self.assertEqual(m.gate(old, head, 100, known), want)
        self.assertEqual(m.unpack("current", data[0])[1], ())

    def test_all_short_histories(self):
        for past in itertools.product((-1, 0, 1, 2, 4), repeat=4):
            packets = m.pack(5, 1, (True, 4), past)
            a, b = m.unpack("compressed", packets[5])
            for lag in range(1, 5):
                prev = (5 - lag, past[lag - 1], 0, 0)
                for cap in (1, 2, 3, 4):
                    expected = False
                    for v in reversed(past[:lag]):
                        if v <= 0:
                            expected = False
                        elif v > cap:
                            expected = True
                    self.assertEqual(m.gate(prev, a, cap, b), expected)

    def test_truncation_not_equivalent(self):
        p = m.pack(8, 50, (), (60, 70, 110, 0, 150))
        for mode, b, want in zip(
            m.ARMS[2:], p[2:], (False, False, False, True, True), strict=True
        ):
            current, history = m.unpack(mode, b)
            self.assertEqual(m.gate((2, 80, 0, 0), current, 100, history), want)

    def test_invalid_evidence(self):
        raw = m.HEAD.pack(5, 10, 0, 0)
        for body in (
            ([1, 9],),
            ([1, 50], [1, 70]),
            ([1, 0], [2, 100]),
            ([6, 17],),
            ([1, -2],),
        ):
            with self.assertRaises(ValueError):
                m.unpack("compressed", raw + b"".join(m.PAIR.pack(*x) for x in body))
        with self.assertRaises(ValueError):
            m.pack(1, 1, (), (1, 2))

    def test_replay_distinct_causes(self):
        values = (120, 90, 89, 120, 90, 88, 0, 90)
        rows = [(m.prior.DAY * i, p, ()) for i, p in enumerate(values)]
        seq, z = m.prior.replay(rows, 100)
        x = m.blank()["3"][0]
        m.case(seq, list(m.offered(rows)), 100, 3, 1, z["new"], x)
        self.assertEqual(x["counts"]["possible"], 1)
        self.assertEqual(x["policies"]["changed"]["duplicate"], 1)
        self.assertEqual(x["policies"]["current"]["hit"], 0)
        self.assertEqual(x["policies"]["compressed"]["hit"], 1)

    def test_frozen(self):
        data = m.frozen()
        for sets in data["groups"].values():
            for periods in sets.values():
                ref = periods["1"][0]
                for p, phases in periods.items():
                    record = m.combine(phases)
                    self.assertEqual(
                        record["counts"]["eligible"], ref["counts"]["eligible"] * int(p)
                    )
                    self.assertEqual(
                        record["policies"]["compressed"]["hit"],
                        record["policies"]["raw"]["hit"],
                    )
        data["groups"]["colesDaily"]["90"]["1"][0]["counts"]["eligible"] -= 1
        with self.assertRaises(ValueError):
            m.verify(data)
