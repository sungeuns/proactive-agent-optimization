"""Independent checks for the unseen-date Coles experiment. No raw data required."""

import itertools
import json
import unittest
from collections import Counter
from decimal import Decimal
from unittest.mock import patch

from optional import catch_renew_unseen as u


def synthetic(key, values):
    return [{} if v is None else {key: (v, 0)} for v in values]


class Unseen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = u.verify()

    def test_filter_and_duplicates(self):
        ordinary = {
            "availability": True,
            "availabilityType": "InStoreAndOnline",
            "id": 1,
            "size": "3g",
            "store": 0,
            "pricing": {
                "now": 3,
                "was": 0,
                "unit": {"quantity": 1, "isWeighted": False},
                "onlineSpecial": False,
            },
            "restrictions": {
                "liquorAgeRestrictionFlag": False,
                "tobaccoAgeRestrictionFlag": False,
                "restrictedByOrganisation": False,
            },
        }
        special = {
            **ordinary,
            "pricing": {
                **ordinary["pricing"],
                "now": 2,
                "was": 3,
                "promotionType": "SPECIAL",
            },
        }
        self.assertEqual(u.eligible(ordinary), (300, 0))
        self.assertEqual(u.eligible(special), (200, 300))
        self.assertIsNone(
            u.eligible(
                {**special, "pricing": {**special["pricing"], "onlineSpecial": True}}
            )
        )
        self.assertIsNone(u.cents(Decimal("0.001")))
        self.assertIsNone(u.cents(True))
        data, counters = u.parse(
            [
                u.encode(r)
                for r in (
                    ordinary,
                    special,
                    {**special, "size": "5g"},
                    {**ordinary, "store": 2},
                )
            ]
        )
        self.assertEqual(data, {(1, "5g"): (200, 300)})
        self.assertEqual(
            (counters["rows"], counters["store_zero"], counters["duplicates"]),
            (4, 3, 1),
        )

    def test_partial_and_complete_all_sequences(self):
        for rest in itertools.product((None, 9, 10, 11, 12), repeat=5):
            prices = (10, *rest)
            seq = synthetic(1, prices)
            short = u.profile(seq)
            for rate in (100, 110):
                cap = rate // 10
                score = u.observations(seq, set(), rate)
                n = score["counts"]
                valid = prices[-1] is not None and prices[-1] <= cap
                mid = prices[1:-1]
                positions = {
                    j for j, v in enumerate(mid, 1) if v is not None and v > cap
                }
                partial = None in mid
                known = valid and bool(positions)
                self.assertEqual(n["gap_witness"], int(known and partial))
                self.assertEqual(n["gap_unknown"], int(valid and partial and not known))
                self.assertEqual(u.counts(score).total(), int(known and not partial))
                if rate == 100:
                    self.assertEqual(u.meets(short).total(), int(known))
                    for pattern in ((1,), (2,), (3,), (4,), (1, 3), (2, 4)):
                        self.assertEqual(
                            u.matches(u.meets(short), u.mask(pattern)),
                            int(valid and bool(positions.intersection(pattern))),
                        )

    def test_without_future_date(self):
        train = self.doc["stats"]["train"]["100"]
        for k in (1, 2):
            picks = set()
            for h in u.HORIZONS:
                schedule = u.fit(train, h, k)
                picks.add(schedule[2][4])
                day = u.positions(schedule, h, k, "2024-06-07")
                self.assertTrue(all(0 < i < h for i in day["unknown"]))
            self.assertEqual(len(picks), 1)
        self.assertLess(max(u.TRAIN), min(u.TEST))
        self.assertEqual(u.even(7, 1), (3,))

    def test_oracle_from_direct_search(self):
        by_h = self.doc["extension"]["evidence"]["test"]
        for k in (1, 2):
            best = 0
            for trial in itertools.combinations(range(1, 10), k):
                n = 0
                for by_day in by_h.values():
                    for record in by_day.values():
                        for category in ("partial", "complete"):
                            for pattern, total in record[category].items():
                                if any(
                                    int(pattern) // (2 ** (i - 1)) % 2 for i in trial
                                ):
                                    n += total
                best = max(n, best)
            got = sum(
                row["local"]["oracle" + str(k)]["partial"]
                + row["local"]["oracle" + str(k)]["complete"]
                for row in self.doc["extension"]["scores"]["periods"].values()
            )
            self.assertEqual(got, best)

    def test_late_and_outage(self):
        seq = synthetic("a", (10, None, 10, 20, None, 10))
        p = u.profile(seq)
        self.assertEqual(u.meets(p), Counter({4: 1}))
        obs = {u.TEST[0]: p}
        rows = u.outages(obs, 5, (3,))
        self.assertEqual([r["seller"] for r in rows], [1, 0, 0, 0, 1, 1, 1, 1, 1])
        self.assertTrue(all(r["union"] == r["direct"] == 1 for r in rows))
        self.assertEqual(
            u.client(obs, 5, (3, 4)),
            {"complete": 0, "partial": 1, "calls": 3, "early_calls": 2},
        )
        self.assertEqual(u.client(obs, 5, (2, 5))["calls"], 2)
        self.assertFalse(u.matches(u.meets(p), 3))
        self.assertTrue(u.matches(u.meets(p), 7))

    def test_held_out_three_date_gap(self):
        ext = self.doc["extension"]
        groups = ext["evidence"]["test"]
        given = ext["scores"]["schedule"]["learned2"]
        projection = u.additional_comparison(groups, given)
        actual = min(projection, key=lambda row: row["seller"])
        self.assertEqual(actual, {"seller": 4191, "direct": 13849, "union": 14048})
        total = Counter()
        for records in groups.values():
            for day, record in records.items():
                t = u.TEST.index(day)
                for category in ("partial", "complete"):
                    for value, num in record[category].items():
                        visible = [
                            i for i in range(1, 10) if int(value) // (2 ** (i - 1)) % 2
                        ]
                        listed = any(t + i not in (3, 4, 5) for i in visible)
                        remembered = any(i in given for i in visible)
                        total["seller"] += num * listed
                        total["direct"] += num * remembered
                        total["union"] += num * int(remembered or listed)
        self.assertEqual(dict(total), actual)

    def test_no_download_and_archived_days(self):
        with patch(
            "urllib.request.build_opener", side_effect=AssertionError("network")
        ):
            u.verify()
            with self.assertRaises(ValueError):
                u.source.retrieve("https://invalid.example/", True)
        with self.assertRaises(ValueError):
            u.source.source("2024-05-14")
        self.assertTrue("13%3A26%3A46" in u.source.source("2024-06-21")[0])
        self.assertEqual(len(u.PAST), 113)

    def test_saved_changes_are_rejected(self):
        modified = json.loads(u.OUT.read_bytes())
        modified["results"]["100"]["7"]["methods"]["weekday1"]["hit"] += 1
        with self.assertRaises(ValueError):
            u.validate(modified)
        modified = json.loads(u.OUT.read_bytes())
        modified["extension"]["scores"]["outages"][3]["seller"] += 1
        with self.assertRaises(ValueError):
            u.validate(modified)


if __name__ == "__main__":
    unittest.main()
