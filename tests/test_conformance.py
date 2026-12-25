import json
import unittest

from pao.conformance import VECTOR, check


class Conformance(unittest.TestCase):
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
