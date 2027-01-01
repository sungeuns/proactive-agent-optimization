"""Small independent transition tables, enrollment invariants and archive checks."""

import json
import unittest
from collections import Counter
from itertools import product

from optional import catch_renew_rival_history as h


def window(start, prev, today):
    return h.score(
        [[a] * 6 + [b, c] for a, b, c in zip(start, prev, today, strict=True)], 0, 100
    )


class RivalHistory(unittest.TestCase):
    def test_exhaustive_two_outlet(self):
        # Brute-force the missing prices in both endpoints of the last pair.
        for values in product((-1, 100, 101), repeat=6):
            start, prev, today = values[:2], values[2:4], values[4:]
            c = window(start, prev, today)
            before = [i for i, p in enumerate(prev) if p == 100]
            new = [i for i, p in enumerate(today) if p == 100 and prev[i] == 101]
            armed = 100 in start + prev
            self.assertEqual(c["armed"], int(armed))
            if not armed:
                continue
            if -1 in prev + today:
                opts = [(p,) if p > 0 else (100, 101) for p in prev + today]
                possible = [
                    min(v[:2]) > 100 and min(v[2:]) <= 100 for v in product(*opts)
                ]
                self.assertEqual(c["possiblePartial"], int(any(possible)))
                self.assertEqual(c["certainPartial"], int(all(possible)))
                self.assertEqual(c["full"], 0)
                continue
            self.assertEqual(c["entered"], int(bool(new)))
            self.assertEqual(c["sellers"], len(new))
            self.assertEqual(c["group"], int(not before and bool(new)))
            self.assertEqual(c["storeRepeat"], sum(start[i] == 100 for i in new))
            self.assertEqual(
                c["repeatOnReturn"],
                int(not before and any(start[i] == 100 for i in new)),
            )
            self.assertEqual(c["better"], 0)

    def test_new_seller_reopens_group(self):
        c = window([100, 120], [101, 110], [101, 99])
        self.assertEqual((c["group"], c["storeRepeatDays"], c["firstOnly"]), (1, 0, 1))

    def test_both_outlets_renew_but_user_gets_one(self):
        c = window([100, 99], [101, 101], [100, 100])
        self.assertEqual((c["group"], c["storeRepeat"], c["repeatOnReturn"]), (1, 2, 1))

    def test_handoff_and_strict_improvement(self):
        for a, b, better in (
            (120, 91, 0),
            (120, 89, 1),
            (88, 88, 0),
            (90, 89, 1),
            (100, 90, 0),
        ):
            c = window([80, 110], [90, 110], [a, b])
            self.assertEqual(
                (c["hold"], c["handoff"], c["better"]), (a <= 100, a > 100, better)
            )

    def test_gap_does_not_cross(self):
        c = window([95, 101], [0, 101], [91, 110])
        self.assertEqual(
            (c["group"], c["certainPartial"], c["naivePartial"]), (0, 0, 1)
        )
        c = window([95, 101], [105, 101], [91, -1])
        self.assertEqual(
            (c["group"], c["certainPartial"], c["naivePartial"]), (0, 1, 1)
        )

    def test_first_seven_days_only(self):
        shops = [(i, [100 + i] * 7 + [10]) for i in range(7)]
        first = h.enrollment(shops[::-1])
        shops[0][1][7] = -1
        shops[6][1][7] = 99
        self.assertEqual(first[0], 0)
        self.assertEqual(h.enrollment(shops)[2], [100, 101, 102, 103, 104])
        self.assertIsNone(h.enrollment(shops[:4]))

    def test_no_cross_district_or_code_merge(self):
        panel = {(i, 1): [100] * 8 for i in range(4)}
        panel[4, 2] = [101] * 8
        panel[5, 1] = [100] * 8
        locations = dict.fromkeys(range(5), ("S", "A")) | {5: ("S", "B")}

        def lists():
            x = h.collect(panel, {1: "fresh", 2: "other"}, locations)
            return x["cells"]["daily5"]["fresh"]["lists"]

        self.assertEqual(lists(), 0)
        locations[5] = ("S", "A")
        self.assertEqual(lists(), 1)

    def test_weekly_points_only(self):
        # Index 1 anchors this weekly watch, index 8 goes above and index 15 reopens.
        col = [-1] * 17
        col[1], col[8], col[15] = 99, 101, 100
        c = h.score([col, col], 1, 100, 7)
        self.assertEqual((c["pairs"], c["full"], c["group"]), (2, 2, 1))
        self.assertEqual(h.score([col, col], 1, 100)["full"], 0)

    def test_archive(self):
        self.assertEqual(h.bank.digest(h.OUT), h.PIN)
        data = json.loads(h.OUT.read_bytes())
        h.audit(data)
        totals = Counter()
        for d in data["data"].values():
            for c in d["cells"]["daily5"].values():
                totals.update(c)
        self.assertEqual(sum(d["rows"] for d in data["data"].values()), 57012237)
        self.assertGreater(totals["hold"], 0)
        self.assertGreater(totals["group"], totals["repeatOnReturn"])
        data["data"]["2026Q3"]["cells"]["daily5"]["fresh"]["group"] += 1
        with self.assertRaises(ValueError):
            h.audit(data)


if __name__ == "__main__":
    unittest.main()
