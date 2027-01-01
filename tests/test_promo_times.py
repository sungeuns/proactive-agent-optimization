"""Offline checks against Woo coupon persistence and the projected guest carts."""

import json
import unittest
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo

from optional import promo_times as lab


class PromoTimesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.OUT.read_bytes())
        cls.summary = lab.report(cls.data)

    def test_inputs_never_guess_the_offset(self):
        self.assertEqual(
            lab.instant("2026-12-26T00:00:00+0530"), lab.instant("2026-12-25T18:30:00Z")
        )
        self.assertEqual(
            lab.instant("2026-11-01T01:30:00-0500")
            - lab.instant("2026-11-01T01:30:00-04:00"),
            3600,
        )
        for bad in (
            "2026-02-29T12:00:00Z",
            "2026-03-29",
            "2026-03-29T02:30:00",
            "2026-10-25T02:30:00-00:00",
            "2026-10-25T02:30:00+05:80",
            "2026-10-25T02:30:00+14:15",
            "2026-10-25T02:30:00.5Z",
            0,
        ):
            with self.assertRaises(ValueError):
                lab.instant(bad)

    def test_both_windows_and_permission(self):
        t = lab.instant("2026-12-26T00:00:00Z")
        a, b = lab.wire(t - 60, t + 45), lab.wire(t, t + 60)
        for effective, display in ((a, b), (b, a)):
            for delta, expected in (
                (-1, False),
                (0, True),
                (44, True),
                (45, False),
                (60, False),
            ):
                self.assertEqual(
                    lab.may_check(effective, display, t + delta, seller_approved=True),
                    expected,
                )
        self.assertTrue(lab.may_check(a, None, t, seller_approved=True))
        self.assertFalse(lab.may_check(a, None, t, seller_approved=False))
        self.assertFalse(
            lab.may_check(a, lab.wire(t + 45, t + 60), t + 45, seller_approved=True)
        )
        for value in (
            "",
            lab.wire(t, t),
            lab.wire(t, t - 1),
            lab.wire(t, t + 183 * 86400 + 1),
        ):
            with self.assertRaises(ValueError):
                lab.may_check(value, a, t, seller_approved=True)

    def test_utc_matches_calendar_targets(self):
        self.assertEqual(self.summary["calendar"], 208)
        self.assertEqual(self.summary["cart_count"], 95)
        for zone, row in self.data.items():
            for day in lab.DAYS:
                table = row["calendar"]
                stamp = table[f"{day}/epoch"]["stored"]
                for name in ("colon", "compact", "utc"):
                    self.assertEqual(
                        lab.instant(table[f"{day}/{name}"]["given"]), stamp
                    )
                self.assertEqual(table[f"{day}/utc"]["stored"], stamp)
                self.assertEqual(table[f"{day}/tomorrow"]["stored"], stamp)
                self.assertEqual(table[f"{day}/exclusive"]["stored"], stamp - 1)
                shift = table[f"{day}/colon"]["stored"] - stamp
                self.assertEqual(shift, 1800 if zone == "Asia/Kolkata" else 0)

    def test_dst_ambiguous_local_times(self):
        for zone, n in (("America/New_York", 0), ("Europe/Paris", 1)):
            cal = self.data[zone]["calendar"]
            self.assertEqual(cal["fold"]["stored"], cal[f"fold_{n}"]["stored"])
            self.assertEqual(cal["fold_1"]["stored"] - cal["fold_0"]["stored"], 3600)
            gap = datetime.fromtimestamp(cal["gap"]["stored"], ZoneInfo(zone))
            self.assertEqual(gap.strftime("%H:%M"), "03:30")
        self.assertEqual(self.summary["storage"]["seconds"]["shifted"], 4)

    def test_unqualified_date_transfer_depends_on_site(self):
        self.assertEqual(
            self.summary["cross_zone"],
            {
                "pairs": 100,
                "early": 50,
                "late": 50,
                "max_seconds": 50400,
            },
        )

    def test_direct_vs_normalized_cart_approval(self):
        groups = self.summary["cart_errors"]
        self.assertEqual(
            groups["compact"], {"compared": 10, "late_accept": 1, "early_reject": 3}
        )
        self.assertEqual(groups["colon"]["late_accept"], 1)
        self.assertEqual(
            groups["utc"], {"compared": 10, "late_accept": 0, "early_reject": 0}
        )
        self.assertEqual(groups["epoch"], groups["utc"])
        boundary = self.summary["approved"]
        self.assertEqual(
            [boundary[f"epoch/{offset}"] for offset in (-1, 0, 1)], [0, 5, 5]
        )
        self.assertEqual(
            [boundary[f"exclusive/{offset}"] for offset in (-1, 0, 1)], [0, 0, 5]
        )
        self.assertEqual(boundary["draft/900"], 0)

    def test_replay_marks_different_failure_modes(self):
        windows = self.summary["windows"]
        self.assertEqual(windows["cart"]["false"], 15)
        self.assertEqual(windows["both_windows"]["false"], 5)
        self.assertEqual(windows["gated_cart"], {"true": 10, "false": 0, "missed": 0})
        trial = lab.replay(self.data["UTC"]["live"])
        self.assertTrue(trial["precheck"]["decisions"]["cart"])
        self.assertFalse(trial["precheck"]["decisions"]["display"])
        self.assertFalse(trial["unpublished"]["decisions"]["cart"])

    def test_do_not_accept_altered_results(self):
        for path, key, value in (
            ((), "orders", False),
            (("live", 0), "stored", 5),
            (("live", 1, "quote"), "total", 89999),
            (("calendar", "2026-10-25/compact"), "given", 0),
            (("live", 11), "end", 1),
            ((), "live", []),
        ):
            raw = deepcopy(self.data)
            row = raw["Asia/Seoul"]
            for field in path:
                row = row[field]
            row[key] = value
            with self.assertRaises(ValueError):
                lab.report(raw)
