import json
import unittest

from pao.conformance import VECTOR, blind_suite, check


class Conformance(unittest.TestCase):
    def test_unsafe_integer_outcomes_rejected(self):
        suite = blind_suite()
        for revisions, field in ((False, "expected"), (True, "revisions")):
            values = {c["id"]: c[field] for c in suite["cases"]}
            values["r001"] = [2**53] if revisions else 2**53
            with self.assertRaises(ValueError):
                check(suite, values, revisions=revisions)

    def test_incomplete_and_duplicate_receipts(self):
        data = json.loads(VECTOR.read_text())
        expected = {r["id"]: r["expected"] for r in data["cases"]}
        self.assertEqual(len(expected), len(data["cases"]))
        self.assertEqual(check(data, expected), [])
        expected["match"] = 2
        self.assertEqual(check(data, expected), ["match"])
        expected["match"] = True
        with self.assertRaises(ValueError):
            check(data, expected)
        del expected["match"]
        with self.assertRaises(ValueError):
            check(data, expected)
