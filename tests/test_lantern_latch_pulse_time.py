"""Per-item deadline policy and offline verification of recorded screen exposures."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_time_trial as trial

A, B = trial.SKUS


class Timing(unittest.TestCase):
    def setUp(self):
        self.boards = [
            {A: 99000, B: 102000},
            {A: 101000, B: 99000},
            {A: 99000, B: 98000},
        ]
        self.work = trial.base.pending(self.boards)

    def test_late_return_when_only_the_longer_sale_remains(self):
        early = {A: 1700, B: 1800}
        for arm, (status, keys) in {
            "current": (None, {B}),
            "shared": ("expired", set()),
            "after": (None, {A, B}),
            "before": (None, {B}),
        }.items():
            self.assertEqual(
                trial.plan(arm, self.work, early, 1000, "none"), (status, keys)
            )
        other = {A: 1800, B: 1700}
        current = trial.base.pending(self.boards, True)
        self.assertEqual(
            trial.plan("current", current, other, 1000, "none"), ("expired", set())
        )
        self.assertEqual(
            trial.plan("before", self.work, other, 1000, "none"), (None, {A})
        )
        self.assertEqual(
            trial.plan("shared", {A: self.work[A]}, other, 1000, "none"), (None, {A})
        )

    def test_no_cart_calls_on_denial_or_withdrawal(self):
        for arm in trial.ARMS:
            for fault, status in (("denied", "denied"), ("withdraw", "withdrawn")):
                self.assertEqual(
                    trial.plan(arm, self.work, {}, 1000, fault), (status, set())
                )
            self.assertEqual(trial.plan(arm, {}, {}, 1000, "denied"), ("empty", set()))

    def test_eligibility_is_separate_per_sku(self):
        prices = self.boards[-1]
        ends = {A: 3000, B: 4000}
        for t, eligible in ((2299, {A, B}), (2300, {B}), (3299, {B}), (3300, set())):
            self.assertEqual(
                set(trial.target(self.work, prices, ends, t, True)), eligible
            )
        for price in (None, 100001, 97000):
            self.assertEqual(
                set(trial.target(self.work, prices | {A: price}, ends, 1000, True)), {B}
            )
        self.assertFalse(trial.target(self.work, prices, ends, 1000, False))

    def test_hydration_across_final_second_can_revert_only_to_the_regular_price(self):
        state = {"items": {A: [95000, 4000, True]}, "until": {A: 3000}}
        q = {
            "at": 3700,
            "end": 4000,
            "sku": A,
            "unit": 120000,
            "fee": 4000,
            "stock": True,
            "total": 124000,
            "quantity": 1,
            "currency": "KRW",
            "until": 3000,
        }

        def check(**changes):
            return trial.cart([3500, q | changes, 4200], A, state, 3100)

        self.assertEqual(check()["total"], 124000)
        self.assertEqual(check(unit=95000, total=99000)["unit"], 95000)
        for changes in (
            {"end": 3999},
            {"unit": 114000, "total": 118000},
            {"total": 99000},
            {"until": 2000},
        ):
            with self.assertRaises(ValueError):
                check(**changes)
        state["items"][A][2] = False
        with self.assertRaises(ValueError):
            check(stock=False, total=None, fee=None, quantity=0)

    def test_extension_cannot_reopen_but_earlier_cart_cutoff_must_apply(self):
        for fault in ("extend", "shorten"):
            edit = {
                "base": 2000,
                "at": 2100,
                "items": {A: [95000, 4000, True], B: [94000, 4000, True]},
                "until": {A: 4000 if fault == "shorten" else 20000, B: 20000},
            }
            original = {
                "base": 1000,
                "until": {A: 3000 if fault == "extend" else 19000, B: 19000},
            }
            row = {"ready": 4100, "override": [1950, edit, 2150]}
            _, ends, live = trial.effective(row, self.boards, original, fault, 1800)
            self.assertEqual(ends, {A: 3000 if fault == "extend" else 4000, B: 19000})
            self.assertEqual(live, self.boards[-1])
            self.assertEqual(
                set(trial.target(self.work, live, ends, row["ready"], True)), {B}
            )
            edit["until"][A] += 1
            with self.assertRaises(ValueError):
                trial.effective(row, self.boards, original, fault, 1800)


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.read()
        cls.report = trial.grade(cls.doc)

    def test_counts_match_cases_and_observations(self):
        result = self.report
        self.assertEqual(result["cases"], 18)
        self.assertLessEqual(result["gap_ms"], 100)
        self.assertGreaterEqual(result["visible_ms"][0], 420)
        for key in ("carts", "notifications"):
            self.assertEqual(result[key], sum(r[key] for r in result["arms"].values()))
        for arm, stats in result["arms"].items():
            self.assertEqual((stats["eligible"], stats["controls"]), (14, 22))
            self.assertEqual(sum(result["returned"][arm].values()), 36)
            for k, v in stats.items():
                self.assertEqual(
                    sum(row[arm][k] for row in result["by_case"].values()), v
                )
            self.assertEqual(stats["cards"], stats["notifications"] + stats["shared"])
            self.assertEqual(stats["silent"], stats["controls"])
            for k in (
                "unwanted",
                "wrong",
                "late",
                "short",
                "duplicates",
                "retry_notifications",
                "unknown_frames",
            ):
                self.assertEqual(stats[k], 0)

    def test_per_item_cutoffs_save_a_cart_without_suppressing_a_sibling(self):
        result = self.report
        for name, expected in {
            "current": (10, 13, 0),
            "shared": (8, 11, 0),
            "after": (14, 26, 9),
            "before": (14, 17, 0),
        }.items():
            row = result["arms"][name]
            self.assertEqual(
                (row["single"], row["carts"], row["published_expired_carts"]), expected
            )
            self.assertEqual(row["shortened_expired_carts"], 1)
            self.assertEqual(row["expired_carts"], 1 + row["published_expired_carts"])
        for case in ("first_ends", "second_ends", "unpublished_extension"):
            row = result["by_case"][case]
            self.assertEqual(row["shared"]["single"], 0)
            self.assertEqual(row["before"]["single"], 1)
            self.assertEqual(row["before"]["carts"], 1)
            self.assertEqual(row["after"]["carts"], 2)
        for arm in trial.ARMS:
            self.assertEqual(result["by_case"]["unpublished_cut"][arm]["single"], 1)
            for case in ("denied", "withdraw", "closed", "unchanged"):
                self.assertEqual(result["by_case"][case][arm]["carts"], 0)

    def test_screen_proof_is_independent_of_cart_and_callback(self):
        doc = deepcopy(self.doc)
        row = next(r for r in doc["rows"] if r["arms"]["before"]["notify"])
        before = row["arms"]["before"]
        for sample in before["samples"]:
            sample[1] = "blank"
        stats = trial.grade(doc)["by_case"][row["case"]]["before"]
        self.assertGreater(stats["cards"], 0)
        self.assertEqual(stats["single"], 0)
        self.assertEqual(stats["missed"], stats["eligible"])

    def test_product_cutoff_does_not_imply_cart_reversion(self):
        rows = self.report["by_case"]
        # An extension after the original notice expired is a missed seller
        # deadline, not a cart measured after the currently configured end.
        extended = rows["unpublished_extension"]["after"]
        self.assertEqual(extended["published_expired_carts"], 1)
        self.assertEqual(
            extended["after_expiry_sale"] + extended["after_expiry_regular"], 0
        )
        totals = self.report["arms"].values()
        self.assertEqual(sum(s["after_expiry_sale"] for s in totals), 10)
        self.assertEqual(sum(s["after_expiry_regular"] for s in totals), 2)
        self.assertEqual(sum(s["expired_carts"] for s in totals), 13)

    def corrupt(self, path, value):
        copy = self.doc.copy()
        here = copy
        for key in path[:-1]:
            here[key] = here[key].copy()
            here = here[key]
        here[path[-1]] = value
        with self.subTest(path=path), self.assertRaises(ValueError):
            trial.grade(copy)

    def test_reject_edited_source_expiry_or_independent_shop_evidence(self):
        self.corrupt(("sources",), {})
        self.corrupt(("after", "orders"), 1)
        root = ("rows", 0)
        for path, value in (
            (("stamp",), "0" * 64),
            (("ready",), 0),
            (("steps", 0, "edit", 1, "base"), 0),
            (("steps", 0, "edit", 1, "until", A), 0),
            (("steps", 0, "edit", 1, "items", B, 1), 0),
            (("notice", "ends", A), 0),
            (("sync", "current", "through"), 0),
        ):
            self.corrupt(root + path, value)
        for i, row in enumerate(self.doc["rows"]):
            if "override" in row:
                self.corrupt(("rows", i, "override", 1, "until", A), 0)
            if "withdraw" in row:
                self.corrupt(("rows", i, "withdraw", "after", 1, "status"), "accepted")

    def test_reject_missing_or_misrepresented_check_display_or_retry(self):
        for arm in trial.ARMS:
            i = next(
                i for i, r in enumerate(self.doc["rows"]) if r["arms"][arm]["notify"]
            )
            root = ("rows", i, "arms", arm)
            rec = self.doc["rows"][i]["arms"][arm]
            sku = next(iter(rec["carts"]))
            for path, value in (
                (("screen",), 4),
                (("carts",), {}),
                (("carts", sku, 1, "currency"), "USD"),
                (("carts", sku, 1, "until"), 0),
                (("carts", sku, 1, "quantity"), True),
                (("first", 1, "cards"), []),
                (("retry", 0), 0),
                (("retry", 1, "status"), "accepted"),
                (("notify", 0, "key"), "x"),
                (("notify", 0, "id"), 0),
                (("samples",), []),
            ):
                self.corrupt(root + path, value)
