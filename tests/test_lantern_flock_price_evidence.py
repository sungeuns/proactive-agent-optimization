"""Saved screen trials and the separate cart-based rank and budget calculation."""

import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from optional import lantern_flock_price as replay


class PriceEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.runs = replay.check(cls.doc)

    def reject(self, *changes):
        for path, value in changes:
            with self.subTest(path=path):
                doc = deepcopy(self.doc)
                obj = doc
                for key in path[:-1]:
                    obj = obj[key]
                obj[path[-1]] = value
                with self.assertRaises(RuntimeError):
                    replay.check(doc)

    def test_archive_requires_pin_canonical_and_bound_sources(self):
        with patch.object(replay, "PIN", "f" * 64), self.assertRaises(RuntimeError):
            replay.load()
        with (
            patch.object(replay.lab.h.lab, "canonical", return_value=b"{}"),
            self.assertRaises(RuntimeError),
        ):
            replay.load()
        self.reject(
            (("writer",), "flock-choice"),
            (("sources", replay.exp.PLAN), "other"),
            (("sources", replay.exp.PHP), "other"),
            (("sources", "tools/lantern_flock_price.py"), "other"),
            (("versions", "timezone"), "UTC"),
            (("orders",), False),
            (("requests",), 330),
            (("guests",), 141),
        )

    def test_measured_trials_use_exactly_one_cart_per_grant(self):
        self.assertEqual(
            [row["slot"] for row in self.runs], [10, 1, 100, 2, 50, 3, 20, 5]
        )
        self.assertEqual(100 + sum(row["guests"] for row in self.runs), 140)
        self.assertEqual(203 + sum(row["requests"] for row in self.runs), 331)
        seen = []
        for row in self.runs:
            for mode in replay.MODES:
                score = row["modes"][mode]
                expect = mode != "list" or row["slot"] == 1
                self.assertEqual(score["status"], "ready" if expect else "exhausted")
                self.assertIs(score["success"], expect)
                self.assertIs(score["different"], False)
                self.assertEqual((score["requests"], score["carts"]), (3, 1))
                if expect:
                    seen.append(score["ms"])
        self.assertEqual((len(seen), min(seen), max(seen)), (17, 670, 689))

    def test_all_hundred_rankings_and_budgets_without_screen_extrapolation(self):
        modeled = replay.sweep(self.doc)
        self.assertEqual(list(modeled), list(range(1, 101)))
        for budget, scores in modeled.items():
            self.assertEqual(
                scores["list"],
                {"hits": budget, "carts": 100 * budget - budget * (budget - 1) // 2},
            )
            for mode in ("plain", "marked", "known"):
                self.assertEqual(scores[mode], {"hits": 100, "carts": 100})
        self.assertEqual(modeled[100]["list"]["carts"], 5050)

    def test_return_cost_excludes_enrollment_and_reference_guests(self):
        expected = {
            "list": (50704, 1200),
            "plain": (56391, 1186),
            "marked": (56795, 1171),
        }
        for mode, totals in expected.items():
            scores = [r["modes"][mode] for r in self.runs]
            self.assertEqual(
                tuple(sum(s[k] for s in scores) for k in ("wire", "elapsed")), totals
            )

    def test_wrong_reader_minimum_rejected_even_if_unchanged_page(self):
        split = replay.exp.floor.split

        def misread(*args):
            response, (code, end, rows) = split(*args)
            pid, sku, price = rows[-1]
            return response, (code, end, (*rows[:-1], (pid, sku, price + 1)))

        with (
            patch.object(replay.exp.floor, "split", misread),
            self.assertRaises(RuntimeError),
        ):
            replay.check(self.doc)

    def test_each_public_minimum_matches_a_distinct_guest_total(self):
        _, tables, totals = replay.reconcile(self.doc)
        self.assertEqual(totals, list(range(94200, 94300)))
        self.assertIsNone(tables["list"])
        for mode in ("plain", "marked", "known"):
            self.assertEqual(tables[mode], totals)
        self.reject(
            (("truth",), self.doc["truth"][:-1]),
            (("truth", 7), self.doc["truth"][6]),
            (("truth", 99, "amounts", 3), 94298),
            (("truth", 30, "amounts", 1), 10000.0),
            (("truth", 18, "amounts", 2), 1),
            (("truth", 0, "http", 2), 400),
            (("truth", 15, "Cart-Token"), "unexpected"),
            (("truth", 40, "code"), self.doc["rows"][0]["truth"]["code"]),
        )

    def test_product_projection_and_coupon_audits(self):
        row = self.doc["rows"][0]
        self.reject(
            (("catalog", "pairs", 0, 1), "TEA-52"),
            (("prices", "items", 1, 2), 104201),
            (("background", "rows", 0, "members"), row["before"]["members"]),
            (("audit", "items", 100, 2), 104300),
            (("audit", "discount"), 9999),
            (("rows", 0, "before", "code"), self.doc["audit"]["code"]),
            (("rows", 0, "before", "finish"), row["start"] + 1),
            (("rows", 0, "after", "end"), row["after"]["end"] + 1),
            (("rows", 0, "after", "members"), row["before"]["members"]),
            (("rows", 0, "after", "items", 50, 2), 104250),
            (("rows", 0, "reference", "amounts"), row["truth"]["amounts"]),
            (("rows", 0, "truth", "sku"), "TEA-52"),
        )

    def test_position_order_and_grant(self):
        self.reject(
            (("rows",), self.doc["rows"][:-1]),
            (("rows", 1, "slot"), True),
            (("rows", 0, "slot"), 1),
            (("rows", 0, "order"), ["plain", "marked", "list"]),
            (
                ("rows", 0, "baseline", "plain", "save", "page"),
                self.doc["page"]["page"] + 1,
            ),
            (("rows", 0, "arms", "list", "repeat"), ["spent", None]),
            (("rows", 0, "arms", "plain", "repeat"), ["active", None]),
        )
        original = replay.exp.ranking

        def altered(*args):
            first, *others = original(*args)
            return (replace(first, ceiling=94201), *others)

        with (
            patch.object(replay.exp, "ranking", altered),
            self.assertRaises(RuntimeError),
        ):
            replay.check(self.doc)

    def test_exact_price_and_membership_rendering(self):
        for phase in ("baseline", "arms"):
            entry = self.doc["rows"][0][phase]

            def body(mode, entry=entry):
                return entry[mode]["reads"][0]["data"]["content"]["rendered"]

            def path(mode, phase=phase):
                return (
                    "rows",
                    0,
                    phase,
                    mode,
                    "reads",
                    0,
                    "data",
                    "content",
                    "rendered",
                )

            self.assertEqual(
                body("marked")
                .replace(" data-ow-floor", "")
                .replace(" data-ow-code", ""),
                body("plain"),
            )
            self.assertTrue(body("plain").startswith(body("list")))
            self.reject(
                (path("plain"), body("marked")),
                (path("marked"), body("marked").replace("94299", "94298")),
                (path("plain"), body("plain").replace("94201", "94200")),
                (path("list"), body("plain")),
                (("rows", 0, phase, "list", "reads"), []),
                (("rows", 0, phase, "marked", "reads", 0, "path"), "/other"),
            )

    def test_wrong_cart_selection_cap_candidate_and_replay(self):
        row = self.doc["rows"][0]
        plain = row["arms"]["plain"]
        listing = row["arms"]["list"]
        self.assertEqual(listing["carts"][0]["amounts"][-1], 94201)
        self.assertEqual(plain["carts"][0]["amounts"][-1], 94200)
        self.reject(
            (("rows", 0, "arms", "list", "candidate"), plain["candidate"]),
            (("rows", 0, "arms", "list", "status"), "ready"),
            (("rows", 0, "arms", "plain", "carts"), listing["carts"]),
            (("rows", 0, "arms", "marked", "carts"), []),
            (("rows", 0, "arms", "plain", "carts"), plain["carts"] * 2),
            (("rows", 0, "arms", "marked", "candidate", "krw"), 94200.0),
            (("rows", 0, "arms", "marked", "candidate", "sku"), "TEA-52"),
            (
                ("rows", 0, "arms", "plain", "candidate", "until"),
                plain["candidate"]["until"] + 1,
            ),
            (("rows", 0, "arms", "marked", "repeat"), ["ready", plain["candidate"]]),
        )

    def test_screen_dispatch_expiry_and_no_phantom(self):
        row = self.doc["rows"][0]
        end = row["after"]["end"] * 1000
        self.reject(
            (("rows", 0, "lanes", "list"), row["lanes"]["plain"]),
            (
                ("rows", 0, "lanes", "plain", "send"),
                row["arms"]["marked"]["closed"] - 1,
            ),
            (("rows", 0, "lanes", "marked", "send"), end - 599),
            (("rows", 0, "lanes", "marked", "first"), end - 100),
            (("rows", 0, "lanes", "marked", "ms"), 691),
            (("rows", 0, "lanes", "plain", "different"), 0),
            (("rows", 0, "arms", "marked", "finish"), end),
        )

    def test_measured_duration_and_outlier_have_separate_metrics(self):
        for ms in (499, 500):
            doc = deepcopy(self.doc)
            doc["rows"][0]["lanes"]["marked"].update(ms=ms, different=True)
            score = replay.check(doc)[0]["modes"]["marked"]
            self.assertIs(score["success"], ms >= 500)
            self.assertIs(score["different"], True)


if __name__ == "__main__":
    unittest.main()
