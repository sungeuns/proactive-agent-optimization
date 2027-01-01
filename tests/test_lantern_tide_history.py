"""Synthetic promotion terms, censoring and endpoint versus uninterrupted survival."""

import json
import unittest
from copy import deepcopy
from datetime import date
from itertools import product

from optional import lantern_tide_history as tide


def fixture(
    day, codes, *, qty="1", end="2026-12-25", overlap="", nested=False, **outer
):
    entries = [
        {"itemcode": code, "minqty": qty, "discountedprice": "123", "rewardtype": "3"}
        for code in codes
    ]
    header = {"allowmultiplediscounts": "0", **outer}
    if nested:
        group = {
            "discounttype": "2",
            "minpurchaseamount": "22",
            "promotionitems": {"item": entries},
        }
        header["groups"] = json.dumps({"group": group})
    else:
        header["promotionitems"] = json.dumps({"promotionitem": entries})
    body = ["2026-12-01", end, header]
    state = tide.r.State(
        date(2026, 12, day),
        {"id": set(codes)} if codes else {},
        {},
        {"id"} if codes else set(),
        set(overlap),
    )
    return state, {"id": body}


def track(codes="123", **kwargs):
    previous, _ = fixture(1, "1")
    now, bodies = fixture(2, codes, **kwargs)
    return list(tide.start_tracks(("branch",), previous, now, bodies))


class Tide(unittest.TestCase):
    def test_terms_and_limits(self):
        self.assertEqual(
            [len(track("123456"[:n])) for n in range(1, 7)], [0, 0, 1, 1, 1, 0]
        )
        (group,) = track("12345", nested=True, qty="2", minqty="1")
        attrs = dict(zip(tide.FIELDS, group.row, strict=True))
        self.assertEqual(
            (attrs["item_min_qty"], attrs["offer_min_qty"]), ("multi", "one")
        )
        self.assertEqual(
            (attrs["minimum_spend"], attrs["discount_type"]), ("positive", "2")
        )
        self.assertEqual((attrs["size"], attrs["existing"]), (4, 1))
        self.assertEqual(attrs["days_to_end_capped_8"], 8)
        tide.verify_row(group.row, 0)

    def test_raw_categorical_markers(self):
        self.assertEqual(
            [tide.quantity(v) for v in (None, "''", "0", "0.5", "1.00", "3", "bad")],
            ["absent", "blank", "zero", "fraction", "one", "multi", "other"],
        )
        self.assertEqual(
            [tide.rate(v) for v in (None, "''", "0%", "-0.8", "4.2%", "-1%", "-1%%")],
            [
                "absent",
                "blank",
                "zero_pct",
                "negative",
                "positive_pct",
                "negative_pct",
                "other",
            ],
        )
        self.assertEqual(
            [tide.marker(v) for v in ("05", "5.2", "100")], ["5", "other", "other"]
        )

    def test_same_code_with_changed_terms_never_counts_as_identical(self):
        for delta in (
            {"qty": "2"},
            {"end": "2026-12-27"},
            {"allowmultiplediscounts": "1"},
        ):
            (group,) = track()
            group.step(*fixture(3, "123", **delta))
            group.step(*fixture(4, "234"))
            self.assertEqual(group.row[-1], [[2, 2, 0, 0], [2, 2, 2, 0]])
            tide.verify_row(group.row, 2)

    def test_changed_group_overlap_or_other_offer(self):
        (group,) = track()
        group.step(*fixture(3, "234", overlap="2"))
        group.step(*fixture(4, "12"))
        group.step(*fixture(5, ""))
        group.step(*fixture(6, "123"))
        self.assertEqual(
            group.row[-1], [[2, 1, 1, 1], [1, 1, 1, 0], [0, 0, 0, 0], [2, 2, 2, 0]]
        )
        tide.verify_row(group.row, 4)

    def test_all_two_code_patterns_for_four_future_days(self):
        for sequence in product(("", "2", "3", "23"), repeat=4):
            (group,) = track()
            for day, codes in enumerate(sequence, 3):
                group.step(*fixture(day, codes))
            strict = sum(all(code in s for s in sequence) for code in "23")
            self.assertEqual(group.row[-1][-1], [len(sequence[-1])] * 3 + [strict])
            tide.verify_row(group.row, 4)

    def test_fixed_deadline_includes_missing_followup_but_no_observed_loss(self):
        (group,) = track(end="2026-12-03")
        (available,) = track()
        available.step(*fixture(3, "123"))
        data = tide.horizon([group.row, available.row], 1)
        self.assertEqual(data["deadline_all"], [1, 2])
        self.assertEqual(data["deadline_observed"], [0, 0])
        self.assertEqual(data["observed"], [1, 2])
        self.assertEqual(data["same"], [1, 1, 2])
        group.step(*fixture(3, "123"))
        tide.verify_row(group.row, 1)
        self.assertEqual(group.row[-1], [[2, 2, 0, 0]])

    def test_missing_store_separate_from_calendar_tail(self):
        (group,) = track()
        data = tide.summary(
            {"2026-12-02": [group.row], "2026-12-05": [group.row]}, date(2026, 12, 5)
        )
        first = data["delays"]["1"]
        self.assertEqual(first["past_end"], [1, 2])
        self.assertEqual(first["missing_branch"], [1, 2])
        self.assertEqual(data["balanced"]["1"]["observed"], [0, 0])
        with self.assertRaises(ValueError):
            list(tide.start_tracks((), fixture(1, "1")[0], *fixture(3, "123")))

    def test_impossible_survival_and_dates(self):
        (group,) = track(end="2026-12-04")
        for steps in (
            [[True, 0, 0, 0]],
            [[3, 3, 3, 3]],
            [[1, 2, 1, 1]],
            [[2, 2, 2, 1]],
            [[2, 2, 1, 1]],
            [[0, 0, 0, 0], [2, 2, 2, 2]],
            [[2, 2, 2, 2], [2, 2, 2, 2]],
        ):
            row = group.row[:-1] + [steps]
            with self.assertRaises(ValueError):
                tide.verify_row(row, 2)
        with self.assertRaises(ValueError):
            tide.verify_row(group.row[:-1] + [[[2, 2, 2, 2]]], 0)

    def test_reference_cohort_and_recomputed_tamper(self):
        doc = tide.load()
        combined = doc["summary"]["combined"]
        self.assertEqual(combined["cohort"], [581, 1361])
        self.assertEqual(combined["delays"]["1"]["observed"], [480, 1121])
        self.assertEqual(combined["delays"]["1"]["same"], [449, 458, 1053])
        self.assertEqual(combined["balanced"]["7"]["same"], [144, 175, 397])
        altered = deepcopy(doc)
        altered["summary"]["combined"]["balanced"]["7"]["same"][0] += 1
        with self.assertRaises(ValueError):
            tide.check(altered)
        days = next(iter(doc["sellers"].values()))
        next(iter(days.values())).pop()
        doc["summary"] = tide.combine(doc["sellers"], date.fromisoformat(doc["last"]))
        with self.assertRaises(ValueError):
            tide.check(doc)


if __name__ == "__main__":
    unittest.main()
