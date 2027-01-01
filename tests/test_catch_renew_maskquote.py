import json
import unittest

from optional import catch_renew_maskquote as m


class MaskQuote(unittest.TestCase):
    def test_both(self):
        results = m.verify()
        for n, row in results.items():
            self.assertEqual(
                row,
                {
                    "batch": 23837 * n // 2,
                    "compact": 10361 * n,
                    "correct": 25 * n // 2,
                    "listed": 179 * n,
                    "quotes": 37 * n // 2,
                },
            )

    def test_comparison(self):
        from optional import catch_renew_circulate as shared

        totals = shared.totals(shared.verified())
        for n, row in m.verify().items():
            of = totals["bits" + str(n)]
            self.assertEqual(of["http"] < row["compact"], n == 8)
            self.assertLess(row["compact"], of["total"])

    def test_bad_charge(self):
        orig = json.loads(m.OUT.read_bytes())
        pair = orig["main"]["cases"][0]["queries"][0]
        pair[1][7][1] = pair[0][7][1]
        with self.assertRaises(ValueError):
            m.audit(orig)

    def test_wrong_candidate(self):
        orig = json.loads(m.OUT.read_bytes())
        orig["main"]["cases"][0]["queries"][0][1][5][1] = "WX-101"
        with self.assertRaises(ValueError):
            m.audit(orig)
