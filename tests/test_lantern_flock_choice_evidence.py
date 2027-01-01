"""Offline checks of the declared single-alternative opportunity denominator."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_flock_choice as replay


class ChoiceEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = replay.load()
        cls.runs = replay.check(cls.doc)

    def reject(self, *changes):
        for path, value in changes:
            with self.subTest(path=path):
                doc = deepcopy(self.doc)
                target = doc
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.assertRaises(RuntimeError):
                    replay.check(doc)

    def test_pinned_canonical_evidence(self):
        with patch.object(replay, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            replay.load()
        with (
            patch.object(replay.lab.h.lab, "canonical", return_value=b"{}"),
            self.assertRaises(RuntimeError),
        ):
            replay.load()

    def test_opportunity_includes_cap_but_excludes_revocations(self):
        self.assertEqual([r["kind"] for r in self.runs], list(replay.exp.KINDS))
        self.assertEqual(
            [r["expected"] for r in self.runs],
            [
                "TEA-150",
                "TEA-51",
                "TEA-51",
                "TEA-148",
                "TEA-149",
                "TEA-149",
                None,
                None,
                None,
                None,
            ],
        )
        for mode in replay.exp.MODES:
            scores = [r["modes"][mode] for r in self.runs]
            self.assertEqual(
                [s["status"] for s in scores],
                ["ready"] * 5
                + ["exhausted", "no_candidate", "no_candidate", "revoked", "revoked"],
            )
            self.assertEqual(
                [s["carts"] for s in scores], [1, 1, 1, 3, 1, 1, 0, 0, 0, 1]
            )
            self.assertEqual([s["success"] for s in scores], [True] * 5 + [False] * 5)
            self.assertEqual(scores[8]["requests"], 0)
            self.assertEqual(scores[9]["requests"], 3)

    def test_bounded_reopens_and_control_requests(self):
        self.assertEqual(
            (self.doc["requests"], self.doc["guests"], self.doc["orders"]), (154, 47, 0)
        )
        self.assertEqual(3 + sum(r["requests"] for r in self.runs), 154)
        self.assertEqual(sum(r["guests"] for r in self.runs), 47)
        for mode in replay.exp.MODES:
            scores = [r["modes"][mode] for r in self.runs]
            self.assertEqual(sum(s["carts"] for s in scores), 9)
            self.assertEqual(sum(s["requests"] for s in scores), 27)
            self.assertEqual(
                sum(r["arms"][mode]["repeat"] is not None for r in self.doc["rows"]), 8
            )

    def test_other_screen_samples_remain_visible_in_metrics(self):
        anomalies = [
            (r["kind"], mode, s["ms"])
            for r in self.runs
            for mode, s in r["modes"].items()
            if s["different"]
        ]
        self.assertEqual(anomalies, [("reverse", "plain", 675)])
        observed = [
            s["ms"] for r in self.runs for s in r["modes"].values() if s["ready"]
        ]
        self.assertEqual((len(observed), min(observed), max(observed)), (15, 658, 689))

    def test_screen_success_uses_continuous_duration(self):
        for ms, expected in ((499, False), (500, True)):
            doc = deepcopy(self.doc)
            doc["rows"][0]["lanes"]["live"]["ms"] = ms
            lane = replay.check(doc)[0]["modes"]["live"]
            self.assertTrue(lane["ready"])
            self.assertIs(lane["success"], expected)

    def test_catalog_sources_and_paired_order(self):
        self.reject(
            (("writer",), "flock"),
            (("sources", "tools/lantern_flock.py"), "other"),
            (("sources", replay.exp.PLAN), "other"),
            (("catalog", "pairs", 99, 1), "TEA-51"),
            (("versions", "database"), "other"),
            (("pages", 2, "slug"), "other"),
            (("rows",), self.doc["rows"][:-1]),
            (("rows", 0, "order"), self.doc["rows"][1]["order"]),
            (("requests",), 155),
            (("guests",), 46),
            (("orders",), False),
        )

    def test_complete_enrollment_and_same_page_publication(self):
        path = ("rows", 0, "baseline")
        plain = path + ("plain", "reads", 0)
        original = self.doc["rows"][0]["baseline"]
        marked = original["marked"]["reads"][0]["data"]["content"]["rendered"]
        self.reject(
            (path + ("live", "save"), original["marked"]["save"]),
            (path + ("plain", "save", "page"), self.doc["pages"][2]["page"]),
            (path + ("marked", "reads"), []),
            (path + ("live", "reads", 0, "cache"), None),
            (plain + ("data", "content", "rendered"), marked),
            (plain + ("data", "content", "protected"), True),
            (plain + ("data", "extra"), "unexpected"),
            (
                (
                    "rows",
                    0,
                    "arms",
                    "marked",
                    "reads",
                    0,
                    "data",
                    "content",
                    "rendered",
                ),
                marked,
            ),
            (("rows", 0, "arms", "live", "reads", 0, "path"), "/other"),
        )

    def test_membership_and_independent_reference_cart(self):
        self.reject(
            (("rows", 0, "approved", "approved"), 2),
            (("rows", 0, "build", "rows"), 442),
            (("rows", 0, "reference", "http", 2), 200),
            (("rows", 0, "truth", "amounts", 2), 2500),
            (("rows", 1, "truth", "sku"), "TEA-150"),
            (
                ("rows", 2, "current", "rows", 0, "members"),
                self.doc["rows"][0]["current"]["rows"][0]["members"],
            ),
            (
                ("rows", 3, "current", "rows", 0, "code"),
                self.doc["rows"][2]["truth"]["code"],
            ),
            (
                ("rows", 4, "initial", "rows", 0, "members"),
                self.doc["rows"][0]["initial"]["rows"][0]["members"],
            ),
            (("rows", 5, "truth", "sku"), "TEA-150"),
            (("rows", 6, "reference", "amounts"), None),
            (("rows", 7, "truth", "amounts"), replay.base.PRICES),
        )

    def test_skip_requires_two_verified_higher_priority_quotes(self):
        path = ("rows", 3, "arms", "live")
        arm = self.doc["rows"][3]["arms"]["live"]
        self.assertEqual(
            [b["sku"] for b in arm["carts"]], ["TEA-150", "TEA-149", "TEA-148"]
        )
        self.reject(
            (path + ("used",), 2),
            (path + ("carts",), arm["carts"][1:]),
            (path + ("carts", 1), arm["carts"][0]),
            (path + ("carts", 2, "amounts", 3), 94200.0),
            (path + ("carts", 0, "Cart-Token"), "unexpected"),
            (path + ("candidate", "sku"), "TEA-150"),
            (path + ("candidate", "krw"), 94199),
            (path + ("candidate", "until"), arm["candidate"]["until"] + 1),
            (path + ("repeat", 0), "ready"),
        )

    def test_exhaustion_revocation_and_ineligible_controls(self):
        row = self.doc["rows"][0]["arms"]["plain"]
        self.reject(
            (("rows", 5, "arms", "plain", "status"), "ready"),
            (("rows", 5, "arms", "marked", "carts", 0, "sku"), "TEA-149"),
            (("rows", 6, "arms", "live", "repeat"), ["active", None]),
            (("rows", 7, "arms", "live", "state"), "spent"),
            (("rows", 8, "arms", "plain", "reads"), row["reads"]),
            (("rows", 8, "arms", "live", "reads"), {}),
            (("rows", 8, "arms", "marked", "carts"), ""),
            (("rows", 8, "arms", "live", "used"), 1),
            (("rows", 9, "arms", "marked", "carts"), []),
            (("rows", 9, "arms", "plain", "candidate"), row["candidate"]),
        )

    def test_phantom_early_late_and_overlong_display(self):
        row = self.doc["rows"][0]
        end = row["initial"]["rows"][0]["end"] * 1000
        lane = ("rows", 0, "lanes", "plain")
        self.reject(
            (lane + ("send",), row["arms"]["live"]["closed"] - 1),
            (lane + ("send",), end - 599),
            (lane + ("first",), end - 400),
            (lane + ("ms",), 691),
            (lane + ("different",), 0),
            (lane + ("send",), None),
            (("rows", 5, "lanes", "live", "send"), self.doc["rows"][5]["closed"] - 100),
            (("rows", 9, "lanes", "marked", "ms"), 500),
        )


if __name__ == "__main__":
    unittest.main()
