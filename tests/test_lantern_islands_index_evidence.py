"""Paired page and cart evidence from the indexed, grouped and individual arms."""

import unittest
from copy import deepcopy

from optional import lantern_islands_index as replay


class IndexedEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.runs = replay.check(cls.doc)

    def test_measured_totals(self):
        self.assertEqual((self.doc["requests"], self.doc["orders"]), (118, 0))
        groups = [self.runs[0], self.runs[3]]
        large = self.runs[1:3]
        self.assertEqual(
            [
                sum(x[k]["elapsed"] for x in groups)
                for k in ("each", "old", "bulk", "indexed", "static")
            ],
            [26478, 1757, 1012, 419, 308],
        )
        self.assertEqual(
            [
                sum(x[k]["elapsed"] for x in large)
                for k in ("old", "bulk", "indexed", "static")
            ],
            [2922, 3508, 419, 330],
        )
        self.assertEqual(
            [sum(x[k]["wire"] for x in groups) for k in ("each", "indexed")],
            [219511, 20121],
        )
        self.assertEqual(self.runs[4]["partial"]["requests"], 3)

    def test_unchanged_guest_and_separate_carts(self):
        for row in self.doc["rows"]:
            for k, arm in row["arms"].items():
                with self.subTest(n=row["n"], method=k):
                    self.assertEqual(len(arm["carts"]), 1)
                    self.assertEqual(arm["carts"][0]["total"], 94200)
                    self.assertEqual(arm["outcomes"][-1][0], "ready")
                    self.assertEqual(arm["repeat"], [["spent", None]])
                    self.assertEqual(len(arm["reads"]), 20 if k == "each" else 1)
                    self.assertTrue(
                        all(s == ["existing", None] for s in arm["outcomes"][:-1])
                    )

    def test_tampering(self):
        for keys, value in [
            (("rows", 0, "order", 0), "static"),
            (("rows", 0, "arms", "indexed", "reads", 0, "cache"), None),
            (("rows", 0, "arms", "indexed", "outcomes", 19, 1, "krw"), 94200.0),
            (("rows", 0, "arms", "indexed", "carts", 0, "total"), 104200),
            (("rows", 0, "arms", "indexed", "repeat", 0, 0), "ready"),
            (
                ("rows", 0, "arms", "bulk", "reads", 0, "data", "content", "rendered"),
                "",
            ),
            (("rows", 0, "arms", "bulk", "reads", 0, "data", "extra"), 0),
            (("sources", "tools/lantern_islands_index.py"), "changed"),
        ]:
            with self.subTest(path=keys):
                doc = deepcopy(self.doc)
                target = doc
                for k in keys[:-1]:
                    target = target[k]
                target[keys[-1]] = value
                with self.assertRaises(RuntimeError):
                    replay.check(doc)


if __name__ == "__main__":
    unittest.main()
