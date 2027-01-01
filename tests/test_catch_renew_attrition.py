"""Independent eligibility and cache checks. Requires no source archive."""

import itertools
import json
import unittest
from unittest.mock import patch

from optional import catch_renew_attrition as a


class Attrition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = a.verify()

    def test_four_states_roundtrip(self):
        for after in itertools.product((None, 100, 199, 200, 201), repeat=5):
            states = [a.change(200, x) for x in after]
            restored = a.unpack(a.packed(states, 2), 2, len(states))
            expected = [
                "unknown" if x is None else "outside" if x > 200 else x for x in after
            ]
            self.assertEqual([a.answer(200, p) for p in restored], expected)
            flags = [(int(x != 200), 0) for x in after]
            self.assertEqual(a.unpack(a.packed(flags, 1), 1, 5), flags)
        data = [(0, 0)] * 500 + [(2, 0), (3, 4599)]
        self.assertEqual(a.unpack(a.packed(data, 2), 2, len(data)), data)

    def test_cuts_are_not_missing_rebounds(self):
        prices = (90, 89, 95, 100, 120, None)
        start = {i: (100, 0) for i in range(6)}
        receipt = {i: (90, 100) for i in range(6)}
        result = {i: (v, 0) for i, v in enumerate(prices) if v}
        keys, metrics = a.cut(start, receipt, result)
        self.assertEqual(keys, list(range(6)))
        self.assertEqual(
            metrics["main"],
            {"same": 1, "lower": 1, "partial_rise": 1, "rebound": 2, "missing": 1},
        )
        self.assertEqual(metrics["base"]["label_changes"], 1)
        receipt[2] = (80, 100)
        result[2] = (85, 100)
        self.assertEqual(a.cut(start, receipt, result)[1]["ten"]["raised_inside"], 1)
        del receipt[1]
        self.assertNotIn(1, a.cut(start, receipt, result)[0])

    def test_scope_mismatch(self):
        status = [(2, 0), (0, 0)]
        token = ("store", 3, 4, "drop")
        self.assertEqual(a.apply(200, token, token, 0, status), "unknown")
        self.assertEqual(a.apply(200, token, token, 1, status), 200)
        for wrong in (
            ("store", 2, 3, "drop"),
            ("other", 3, 4, "drop"),
            ("store", 3, 4, "catalog"),
        ):
            with self.assertRaises(ValueError):
                a.apply(200, token, wrong, 1, status)
        with self.assertRaises(ValueError):
            a.apply(200, token, token, -1, status)
        with self.assertRaises(ValueError):
            a.answer(200, (3, 201))

    def test_malformed(self):
        b = a.packed([(3, 234), (1, 0), (2, 0)], 2)
        for corrupt in (b"", b[:-1], b + b"\0", b"\x83\0" + b[1:], b"\3\2\4"):
            with self.assertRaises(ValueError):
                a.unpack(corrupt, 2, 3)
        with self.assertRaises(ValueError):
            a.request([10, 10])
        with self.assertRaises(ValueError):
            a.read_ids(iter([2, 1, 0]), 13)
        with self.assertRaises(ValueError):
            a.unpack(a.packed([(0, 0)], 1), 1, 2)

    def test_collision_costs_and_tail(self):
        before = {i: (100, 120) for i in range(65)}
        after = dict(before)
        del after[0]
        result = a.packets(sorted(before), before, after, "2024-06-19")
        row = result["12"]
        self.assertEqual(row["changed"][1], 1)
        self.assertEqual(row["folded"][1], 2)
        self.assertEqual(row["batch"][0], 6)
        self.assertEqual(row["single"][0], 65)
        self.assertEqual(row["saved"][0], 6)
        self.assertEqual(
            a.packets([], before, after, "2024-06-19")["1"]["drops"], [0] * 5
        )

    def test_every_threshold_from_shared_groups(self):
        frames = self.doc["frames"]["test"]
        for fee in a.FEES:
            for w in a.SIZES:
                extra = self.doc["extension"]["groups"][str(fee)][str(w)]
                counts = [
                    len(range(0, r["counts"]["base"]["candidates"], w)) for r in frames
                ]
                bills = []
                for k in range(1, max(counts) + 1):
                    total = 0
                    for r, n in zip(frames, counts, strict=True):
                        _, _, _, packet, initial = r["cost"][str(w)]["drops"]
                        total += initial + len(range(0, n, k)) * (packet + fee + 16)
                    bills.append(total)
                base = self.doc["results"]["plans"][str(fee)][str(w)]
                self.assertEqual(bills[0], base["client"]["cost"]["drops"][2])
                self.assertEqual(bills[-1], base["origin"]["cost"]["drops"][2])
                for mode, ref in (
                    ("batch", base["origin"]["cost"]["batch"][2]),
                    ("saved", extra["saved"]),
                ):
                    best = [
                        next(
                            (
                                i
                                for i, n in enumerate(bills, 1)
                                if (n < ref if scale == 1 else n * scale <= ref)
                            ),
                            None,
                        )
                        for scale in (1, 10, 100)
                    ]
                    self.assertEqual(best, extra["thresholds"][mode])

    def test_saved_and_tampering(self):
        with patch.object(a, "load", side_effect=AssertionError("raw input")):
            a.verify()
        doc = json.loads(a.OUT.read_bytes())
        doc["frames"]["test"][2]["counts"]["main"]["same"] += 1
        with self.assertRaises(ValueError):
            a.validate(doc)
        doc = json.loads(a.OUT.read_bytes())
        doc["extension"]["groups"]["512"]["12"]["thresholds"]["saved"][1] = 2
        with self.assertRaises(ValueError):
            a.validate(doc)


if __name__ == "__main__":
    unittest.main()
