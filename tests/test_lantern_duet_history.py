"""Synthetic mixed carts are hypothetical, but their product membership can be checked."""

import json
import unittest
from copy import deepcopy
from datetime import date
from itertools import combinations

from optional import lantern_duet_history as d


def fixture(day, codes, *, qty="2", changes=None, others=(), **fields):
    entries = [
        {"itemcode": k, "minqty": qty, **(changes or {}).get(k, {})} for k in codes
    ]
    data = {"promotionitems": json.dumps({"promotionitem": entries}), **fields}
    body = ["2026-12-01", "2026-12-24", data]
    members = {"a": set(codes)} if codes else {}
    if others:
        members["b"] = set(others)
    uniform = {"a"} if codes and d.h.r.b.own(body)[2] else set()
    return d.h.r.State(
        date(2026, 12, day), members, {}, uniform, set(others) & set(codes)
    ), {"a": body}


def start(old="1", current="123", others=(), **kw):
    prior, _ = fixture(1, old)
    now, bodies = fixture(2, current, others=others, **kw)
    (group,) = d.h.start_tracks(("test",), prior, now, bodies)
    body = bodies["a"]
    units = d.u.unit_row(group, body[2])
    return d.Follow(group, prior, now, body, units, set())


class Duet(unittest.TestCase):
    def test_select_only_minima_two_or_three(self):
        for quantity in ("1", "2", "3", "4", "below_one", "absent", "other"):
            for loc, item, offer in (
                ("item", quantity, "blank"),
                ("offer", "absent", quantity),
            ):
                row = [3, item, offer, "0", "blank", 0, "absent"]
                expected = loc + "_" + quantity if quantity in ("2", "3") else None
                self.assertEqual(d.focus(row), expected)
        self.assertIsNone(d.focus([2, "2", "3"]))

    def test_old_and_overlapping_members_counted_once(self):
        rec = start(current="12345", others="45")
        data = d.stats([rec.detail])["counts"]
        self.assertEqual(
            (
                data["full"],
                data["fresh"],
                data["old"],
                data["overlap"],
                data["candidates"],
            ),
            (5, 4, 1, 2, 2),
        )
        self.assertEqual(
            (data["pairs"], data["candidate_pairs"], data["pairs_across_sets"]),
            (10, 1, 6),
        )

    def test_three_units_can_be_listed_on_two_products(self):
        rec = start(
            old="",
            current="12",
            qty="3",
            allowmultiplediscounts="1",
            minnoofitemofered="12",
        )
        self.assertEqual(d.stats([rec.detail])["counts"]["full_below_min"], 1)
        self.assertEqual(
            rec.detail["signals"],
            ["stacking", "positive_aux", "aux_gt_qty", "aux_gt_full"],
        )

    def test_text_is_not_equivalent_to_a_typed_key(self):
        rec = start(
            promotiondescription="No mix and match, same SKU, multiples of 2",
            remarks="choose from list",
        )
        self.assertEqual(
            rec.detail["signals"], ["description", "mix", "same", "repeat", "selection"]
        )
        explicit = start(additionalrestrictions=json.dumps({"mixitems": "0"}))
        self.assertEqual(explicit.detail["signals"], ["direct_key"])
        self.assertNotIn("mixitems", json.dumps(explicit.detail))
        self.assertNotIn("same SKU", json.dumps(rec.detail))

    def test_same_size_replacement_hides_lost_neighbor(self):
        rec = start()
        rec.step(*fixture(3, "234"))
        rec.step(*fixture(4, "12"))
        self.assertEqual(rec.detail["next"], [1, 1, 0, 2, 2, 2, 2, 2, 1, 1])
        d.verify_row(rec.detail)
        data = d.stats([rec.detail])["counts"]
        self.assertEqual(
            (data["changed_but_all"], data["replaced"], data["stable_pairs_at_risk"]),
            (1, 1, 2),
        )

    def test_quantity_and_other_limits_compared_per_product(self):
        rec = start()
        rec.step(
            *fixture(
                3, "123", changes={"2": {"maxqty": "3"}, "3": {"rewardtype": "10"}}
            )
        )
        self.assertEqual(rec.detail["next"], [1, 0, 0, 2, 1, 1, 0, 0, 0, 0])
        d.verify_row(rec.detail)
        rec = start(additionalrestrictions='{"additionaliscoupon":"1"}')
        rec.step(
            *fixture(3, "123", additionalrestrictions='{"additionaliscoupon":"0"}')
        )
        self.assertEqual(rec.detail["next"][3:8], [2, 2, 0, 0, 0])

    def test_unchanged_markers_do_not_imply_unchanged_terms(self):
        rec = start(promotiondescription="offer A")
        rec.step(*fixture(3, "123", promotiondescription="offer B"))
        self.assertEqual(rec.detail["next"][3:8], [2, 2, 2, 2, 0])

    def test_absent_event_is_not_an_unobserved_branch(self):
        absent = start()
        absent.step(*fixture(3, ""))
        missing = start()
        data = d.stats([absent.detail, missing.detail])["counts"]
        self.assertEqual((data["observed"], data["event"], data["changed"]), (1, 0, 0))
        d.verify_row(absent.detail)
        d.verify_row(missing.detail)

    def test_explicit_cross_pairs_for_all_32_future_lists(self):
        initial = set("1234")
        focal = set("34")
        for count in range(6):
            for items in combinations("12345", count):
                rec = start("12", "1234")
                rec.step(*fixture(3, items))
                d.verify_row(rec.detail)
                expected = {
                    (a, b)
                    for a in focal
                    for b in initial - focal
                    if a in items and b not in items
                }
                self.assertEqual(
                    d.stats([rec.detail])["counts"]["stable_pairs_at_risk"],
                    len(expected),
                )

    def test_invalid_counts_and_marker_deltas(self):
        rec = start()
        rec.step(*fixture(3, "234"))
        for bad in (
            {"full": 1},
            {"fresh": True},
            {"signals": ["mix"]},
            {"next": [1, 0, 0, 2, 1, 1, 2, 0, 0, 0]},
            {"next": [1, 1, 0, 2, 2, 2, 2, 2, 0, 1]},
            {"next": [0, 0, 0, 1, 0, 0, 0, 0, 0, 0]},
        ):
            with self.assertRaises(ValueError):
                d.verify_row(rec.detail | bad)

    def test_pinned_replay_and_controls(self):
        data = d.load()
        total = data["summary"]["combined"]["all"]["counts"]
        self.assertEqual(
            (total["groups"], total["full"], total["candidates"]), (421, 3792, 1004)
        )
        bad = deepcopy(data)
        bad["summary"]["combined"]["all"]["counts"]["changed"] += 1
        with self.assertRaises(ValueError):
            d.check(bad)
        days = next(iter(data["sellers"].values()))["days"]
        next(iter(days.values())).pop()
        data["summary"] = d.summaries(data["sellers"])
        with self.assertRaises(ValueError):
            d.check(data)


if __name__ == "__main__":
    unittest.main()
