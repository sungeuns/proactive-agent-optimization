"""Separate the integrity of the handoff from the integrity of the observed display."""

import unittest
from copy import deepcopy

from optional import lantern_board_process as v


class Restart(unittest.TestCase):
    def test_evidence(self):
        data = v.load()
        results = v.check(data)
        self.assertEqual(data["requests"], 46)
        self.assertEqual(sum(t[3] >= 500 for row in results.values() for t in row), 3)
        for kind in ("new", "added"):
            self.assertEqual(results[kind][-1], ("spent", 0, 0, 0))
        self.assertEqual(results["revoked"], [("revoked", 0, 0, 0)] * 2)
        self.assertEqual(results["denied"], [("retry", 1, 1, 0)] * 2)
        self.assertEqual(results["retry"][0], ("retry", 1, 1, 0))

    def test_reject(self):
        original = v.load()
        for i, slot, key, value in (
            (0, 0, "candidate", None),
            (0, 1, "reads", [{}]),
            (1, 0, "stored", "watching"),
            (1, 1, "launch", 1),
            (3, 1, "last", 1),
            (4, 1, "count", 42),
            (5, 1, "carts", []),
        ):
            with self.subTest(key=key):
                doc = deepcopy(original)
                doc["rows"][i]["jobs"][slot][key] = value
                with self.assertRaises((RuntimeError, ValueError)):
                    v.check(doc)


if __name__ == "__main__":
    unittest.main()
