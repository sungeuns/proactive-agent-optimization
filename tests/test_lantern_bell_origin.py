"""Check the four equivalent public list responses against fresh Store API observations."""

import unittest

from optional import lantern_bell_origin as lab


class Origin(unittest.TestCase):
    def test_evidence(self):
        for flag in (False, True):
            doc = lab.load(flag)
            stats = lab.verify(doc)
            for size in (100,) if flag else lab.SIZES:
                self.assertEqual(len(stats[size, "current"]), 6)
                self.assertLessEqual(
                    sum(r[0] for r in stats[size, "current"]),
                    sum(r[0] for r in stats[size, "loop"]),
                )
                expected = None
                for phase in range(6):
                    rows = [
                        r
                        for t, n, m, _, r in doc["rows"]
                        if n == size and t == phase and m != "cap"
                    ]
                    self.assertEqual(len(rows), 4)
                    self.assertEqual(
                        len({(r["etag"], r["body"], r["status"]) for r in rows}), 1
                    )
                    self.assertEqual(rows[0]["etag"] == expected, phase % 2 == 1)
                    expected = rows[0]["etag"]

    def test_sql(self):
        stats = lab.verify(lab.load())
        for mode, count in zip(lab.MODES, [265, 90, 190, 15, 8], strict=True):
            self.assertEqual([q for q, t in stats[26, mode]], [count] * 6)

    def test_bad_inputs(self):
        for key, bad in [
            ("body", ""),
            ("status", 304),
            ("etag", None),
            ("query", 0),
            ("total", 1),
            ("impl", "list-current.php"),
        ]:
            doc = lab.load()
            doc["rows"][0][-1][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.verify(doc)
