"""Replay changed eligibility and challenge the evidence before digest checks."""

import unittest
from copy import deepcopy

from optional import lantern_board_digest as v


class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = v.load()

    def test_outcomes(self):
        result = v.check(self.data)
        self.assertEqual(
            {k: q["success"] for k, q in result.items()},
            {"one": 2, "ten": 4, "hundred": 8, "new": 6, "pair": 12, "plain": 12},
        )
        self.assertEqual(result["pair"]["choices"], 13)
        self.assertEqual(result["ten"]["unknown"], 1)
        self.assertEqual(self.data["requests"], 121)
        for k in ("existing", "denied", "absent"):
            self.assertFalse(
                any(
                    t["send"]
                    for r in self.data["rows"]
                    if r["kind"] == k
                    for t in r["lanes"].values()
                )
            )

    def test_contradictions(self):
        for path, value in (
            (("previous", "rows", 0, "members"), [5]),
            (("previous", "rows", 0, "code"), "BAD"),
            (("reference", "total"), 94200),
            (("current", "rows", 0, "end"), 1),
            (("stage", "saved"), 45),
            (("publication", "finish"), 0),
            (("observed", "data", "content", "rendered"), ""),
            (("enrollment", "path"), "/v2/other"),
            (("observed", "start"), 1),
            (("truth", "total"), 94201),
            (("quote", "code"), "UNKNOWN"),
            (("lanes", "pair", "first"), 0),
            (("lanes", "new", "send"), 1),
            (("lanes", "one", "choice"), None),
        ):
            with self.subTest(path=path):
                doc = self.data
                row = deepcopy(doc["rows"][0])
                node = row
                for key in path[:-1]:
                    node = node[key]
                node[path[-1]] = value
                page = v.d.b.Page(**doc["source"])
                with self.assertRaises((RuntimeError, ValueError)):
                    v.check_row(
                        row,
                        ("added", 1),
                        doc["setup"]["ids"],
                        doc["background"],
                        page,
                        doc["background"]["finish"],
                        set(),
                    )


if __name__ == "__main__":
    unittest.main()
