"""Check the repair comparison against every archived store response and frame verdict."""

import hashlib
import json
import unittest
from copy import deepcopy

from optional import catch_renew_repair_review as review


class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = review.lab.OUTPUT.read_bytes()
        cls.fingerprint = hashlib.sha256(raw).hexdigest()
        cls.rows = json.loads(raw)
        cls.summary = review.verify(cls.rows)
        cls.views = review.g.read_views(cls.rows[0])

    def test_not_all_selected_screens_were_confirmed(self):
        self.assertEqual(
            self.fingerprint,
            "c2547901f805ff319df93090dbde3827f2973da8e0a029eab41d7192083ea121",
        )
        for k, hits in zip(
            ("A", "B", "fare"),
            ([2, 3, 2, 1, 4, 4], [2, 2, 2, 1, 3, 4], [2, 3, 2, 1, 3, 3]),
            strict=True,
        ):
            s = self.summary[k]["screens"]
            self.assertEqual([s[m]["hit"] for m in review.lab.MODES], hits)
            self.assertEqual(
                [s[m]["outside"] for m in review.lab.MODES], [2, 1, 0, 0, 0, 0]
            )
            self.assertEqual(
                [s[m]["held"] for m in review.lab.MODES],
                [0, 0, 0, 0, 1, 1] if k == "fare" else [0] * 6,
            )
            self.assertEqual(
                {m: d["unconfirmed"] for m, d in s.items() if "unconfirmed" in d},
                {"amount": {"WX-106": 1}, "markup": {"WX-107": 1}} if k == "B" else {},
            )

    def test_alternative_archives_count_candidates_only(self):
        for info in self.summary.values():
            partial = info["partial"]
            self.assertEqual(
                {
                    k: tuple(len(v[m]["check"]) for m in ("strict", "witness"))
                    for k, v in partial.items()
                },
                {"none": (1, 2), "1": (3, 3), "2": (2, 3), "12": (4, 4)},
            )
            self.assertEqual(
                [
                    len(partial[k]["strict"]["uncertain"])
                    for k in ("none", "1", "2", "12")
                ],
                [4, 2, 2, 0],
            )

    def test_fresh_lookups_cannot_repeat_confirmed_displays(self):
        for row in self.rows:
            self.assertEqual(
                row["restart"]["check"], ["WX-101"] if row["case"] == "fare" else []
            )
            self.assertFalse(set(row["receipts"]) & set(row["restart"]["check"]))
            self.assertEqual(row["selected"]["markup"], row["selected"]["packet"])

    def test_disallow_reordered_delayed_fabricated_or_missing_observations(self):
        for op in (
            lambda x: x["fetch"].reverse(),
            lambda x: x["checks"][0].__setitem__(0, 1),
            lambda x: x["checks"][0].__setitem__(1, x["money"]),
            lambda x: x["written"].pop(),
            lambda x: x.update(damaged=x["money"]),
            lambda x: x.update(after=x["before"]),
            lambda x: x["fetch"][1].__setitem__(3, 1),
        ):
            row = deepcopy(self.rows[0])
            op(row["repair"])
            with self.assertRaises(ValueError):
                review.archive(row, self.views)
