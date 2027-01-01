"""Independent chronological oracle for short histories and size accounting."""

import gzip
import itertools
import json
import unittest
import zlib
from collections import Counter

from optional import catch_renew_feedresume_compact as m


def oracle(current, history, cap):
    if current < 0:
        return "off" if current == -1 else "unknown"
    if current > cap:
        return "high"
    result = "continuous"
    for v in reversed(history):
        if v > cap:
            result = "new"
        if v == -1:
            result = "reopened"
        if v < -1:
            result = "uncertain"
    return result


class TestCompact(unittest.TestCase):
    def test_exhaustive_ages(self):
        for past in itertools.product((-2, -1, 2, 3, 4), repeat=4):
            for now in (1, 2, 3, 4):
                raw = tuple(enumerate(past, 1))
                sparse = m.changes(now, past)
                compressed = m.peaks(now, past)
                self.assertTrue(set(compressed) <= set(sparse))
                for age in (1, 2, 3, 4, 5):
                    for cap in (1, 2, 3, 4):
                        answer = oracle(now, past[: age - 1], cap)
                        for records in (raw, sparse, compressed):
                            self.assertEqual(
                                m.lookup(now, records, cap, age)[0], answer
                            )

    def test_barriers(self):
        self.assertEqual(m.peaks(3, (3, 1, 8, 5, 7, -3, 10, -1)), ((3, 8), (6, -3)))
        self.assertEqual(m.peaks(3, (5, -1, 6)), ((1, 5), (2, -1)))
        self.assertEqual(m.lookup(3, ((1, 5), (2, -1)), 4, 3), ("new", 1))
        self.assertEqual(m.lookup(3, ((1, 5), (2, -1)), 5, 3), ("reopened", 2))
        self.assertEqual(m.lookup(3, ((1, 5), (2, -1)), 5, 2), ("continuous", 2))
        self.assertEqual(m.lookup(-3, (), 80, 3), ("unknown", 0))
        with self.assertRaises(ValueError):
            m.lookup(1, (), 1, 15)

    def test_bad_case_and_plateau(self):
        rising = m.packet((1, 0, 9), tuple(range(2, 15)))
        self.assertEqual(rising.records[1], rising.records[2])
        self.assertEqual(rising.records[1], rising.records[3])
        self.assertGreater(len(rising.data[3]), len(rising.data[1]))
        self.assertEqual(m.packet((5, 1, 9), (5,) * 13).records[3], ())
        self.assertEqual(m.packet((5, 1, 9), (5,) * 13).records[2], ())

    def test_packet_and_sizes(self):
        sample = m.packet((2, 1, 5), (2, 6, 3, 4, -1, 7))
        self.assertEqual(json.loads(sample.data[-1]), [2, 1, 5, [[2, 6], [5, -1]]])
        for body in sample.data:
            raw, gz = m.size(body)
            self.assertEqual(raw, len(body))
            self.assertEqual(gz, len(zlib.compress(body, 6, wbits=31)))
            self.assertEqual(gzip.decompress(zlib.compress(body, 6, wbits=31)), body)

    def test_keep_only_recent_days(self):
        state = m.prior.State
        seq = [state("ready", 200, (True, 1))] + [state("ready", 100, (True, 1))] * 15
        seq[1] = m.prior.OFF
        self.assertEqual(m.make(seq, 15).records[3], ())
        seq[2] = m.prior.UNCLEAR
        self.assertEqual(m.make(seq, 15).records[3], ((13, -3),))
        seq[-1] = m.prior.OFF
        point = m.make(seq, 15)
        self.assertTrue(all(not r for r in point.records))

    def test_aggregate(self):
        data = m.frozen()
        x = data["pairs"]["90"]
        self.assertEqual(x["status"]["total"], 5369)
        self.assertEqual(x["status"]["wrong_current"], 1392 + 57 + 184)
        self.assertEqual(x["cost"]["reverse"]["requests"], 11020)
        for pair in data["pairs"].values():
            info = Counter(pair["status"])
            self.assertEqual(
                info["total"],
                sum(
                    info[k]
                    for k in (
                        "continuous",
                        "new",
                        "off",
                        "high",
                        "unknown",
                        "uncertain",
                        "reopened",
                    )
                ),
            )
        x["status"]["new"] += 1
        with self.assertRaises(ValueError):
            m.validate(data)
