"""Small adversarial paths for the public shipping revision experiment."""

import json
import unittest
from hashlib import sha256
from itertools import product

from optional import catch_renew_outbid_stamp as s


class OutbidStamp(unittest.TestCase):
    def test_reversion_never_certifies_unchanged(self):
        initial = ((95, 5), (100, 10))
        rows = [initial, ((95, 8), (100, 10)), *([initial] * 6)]
        self.assertEqual(s.revisions(rows), (2, 0))
        cases = s.empty()
        s.series(cases, rows)
        first = cases["0"]["A"]
        s.check_case(first)
        self.assertEqual(first["pop"]["returnedAny"], 1)
        self.assertEqual(first["bits"]["checks"], 0)
        self.assertEqual(first["stamp"]["checks"], 1)
        self.assertEqual(cases["2"]["A"]["stamp"]["checks"], 0)

    def test_second_only_after_failure(self):
        start = ((90, 10), (100, 10))
        switch = ((90, 10), (88, 10))
        end = ((80, 22), (81, 9))
        cases = s.empty()
        s.series(cases, [start, *([switch] * 6), end])
        row = cases["0"]["A"]
        s.check_case(row)
        self.assertEqual(row["stamp"]["missed"], 1)
        self.assertEqual(row["retry"]["second"], 1)
        self.assertEqual(row["retry"]["hitB"], 1)
        self.assertEqual(cases["1"]["B"]["pop"]["pairs"], 1)
        cases = s.empty()
        s.series(cases, [*([start] * 7), ((80, 9), (81, 8))])
        self.assertEqual(cases["0"]["A"]["retry"]["second"], 0)

    def test_enumerate_fee_endings(self):
        cases = s.empty()
        start = ((7, 3), (8, 2))
        for a, b, f, g in product(range(7, 12), range(7, 12), range(6), range(6)):
            s.series(cases, [*([start] * 7), ((a, f), (b, g))])
        row = cases["0"]["tie"]
        s.check_case(row)
        self.assertGreater(row["stamp"]["missed"], 0)
        self.assertEqual(row["retry"]["missed"], 0)
        with self.assertRaises(ValueError):
            s.series(cases, [start] * 7)

    def test_pinned(self):
        raw = s.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), s.PIN)
        data = json.loads(raw)
        s.validate(data)
        data["cases"]["0"]["A"]["stamp"]["hits"] += 1
        with self.assertRaises(ValueError):
            s.validate(data)


if __name__ == "__main__":
    unittest.main()
