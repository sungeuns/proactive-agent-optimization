"""Offline checks over both pinned observations. No live shop or browser."""

import json
import unittest
from collections import Counter

from optional import catch_renew_roundtrip as rt


class RoundTripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = rt.verified()
        cls.raw = json.dumps(cls.doc["repeat"])

    def reject(self, change):
        # Bypass the file digest so every fault reaches the independent audit.
        doc = json.loads(self.raw)
        change(doc)
        with self.assertRaises(ValueError):
            rt.audit(doc)

    def test_recorded_runs(self):
        for name in ("first", "repeat"):
            with self.subTest(name=name):
                rows = rt.audit(self.doc[name], self.doc["repeat"])
                self.assertEqual(
                    rt.summary(rows),
                    {
                        "decisions": 176,
                        "samples": 26048,
                        "checks": 72,
                        "shown": 54,
                        "unknown": 0,
                        "correct_window": {
                            "early": 4,
                            "wait": 4,
                            "public": 8,
                            "cart": 8,
                        },
                    },
                )
                self.assertEqual(
                    Counter(r["status"] for r in rows),
                    {
                        "sent": 54,
                        "spent": 34,
                        "off": 30,
                        "skip": 22,
                        "same": 18,
                        "reject": 12,
                        "late": 6,
                    },
                )
                for left, right in zip(rows[::2], rows[1::2], strict=True):
                    self.assertEqual(
                        (left["status"], left["asked"]),
                        (right["status"], right["asked"]),
                    )
                    self.assertEqual(
                        (left["format"], right["format"]), ("html", "json")
                    )

    def test_gap_breaks_continuity_and_deadline_is_exclusive(self):
        result = rt.pixels([[t, "99000"] for t in (0, 100, 201, 202, 2600)], 99000)
        self.assertEqual(
            result,
            {
                "first": 0,
                "last": 2600,
                "span": 100,
                "stale": 1,
                "wrong": 0,
                "unknown": 0,
            },
        )

    def test_unknown_wrong_price_stale_and_unexpected_display(self):
        for lane, index, label in (
            (0, -1, "unknown"),
            (2, -1, "unknown"),
            (0, 50, "99001"),
            (0, -1, "99000"),
            (2, 50, "99000"),
        ):
            with self.subTest(lane=lane, index=index, label=label):

                def corrupt(doc, lane=lane, index=index, label=label):
                    doc["events"][0]["results"][lane]["frames"][index][1] = label

                self.reject(corrupt)

    def test_duplicate_template(self):
        self.reject(lambda d: d["images"].update({"99001": d["images"]["99000"]}))

    def test_discontinuous_or_incomplete_samples(self):
        def suspend(d):
            for t in d["events"][0]["results"][0]["frames"][40:]:
                t[0] += 90

        def truncate(d):
            d["events"][0]["results"][0]["frames"].pop()

        def disguised_as_zero(d):
            d["events"][0]["results"][1]["frames"][0][0] = False

        def too_short(d):
            for frame in d["events"][0]["results"][0]["frames"][45:]:
                frame[1] = "blank"

        for change in (suspend, truncate, disguised_as_zero, too_short):
            with self.subTest(change=change.__name__):
                self.reject(change)

    def test_process_identity_and_activity_order(self):
        def delayed(d):
            d["logs"][0]["activity"][0][0] = d["events"][0]["start"]

        def duplicate(d):
            d["logs"][1]["activity"][0][2] = d["logs"][0]["activity"][0][2]

        def reorder(d):
            log = d["logs"][0]["activity"]
            log[2:4] = reversed(log[2:4])

        def replay(d):
            log = d["logs"][0]["activity"]
            log.append(log[-1])

        for change in (delayed, duplicate, reorder, replay):
            with self.subTest(change=change.__name__):
                self.reject(change)

    def test_display_before_submission_even_if_ttl_matches(self):
        def shift(d):
            h = d["events"][0]["results"][0]["host"]
            h["submit"] += 100
            h["ttl"] -= 100
            h["done"] += 100

        self.reject(shift)

    def test_host_finishes_after_observation(self):
        self.reject(
            lambda d: d["events"][0]["results"][2]["host"].update(
                done=d["events"][-1]["start"]
            )
        )

    def test_skip_does_not_allow_cart_or_notification(self):
        for field in ("reserved", "quote", "received", "submit", "ttl", "notification"):
            with self.subTest(field=field):

                def add(d, field=field):
                    hosts = d["events"][0]["results"]
                    hosts[2]["host"][field] = hosts[0]["host"][field]

                self.reject(add)

    def test_paid_and_receipt_integrity(self):
        for field, value in (
            ("paid", True),
            ("paid", 0),
            ("notification", True),
            ("quote", "forged"),
            ("ttl", 5000),
            ("bytes", 0),
        ):
            with self.subTest(field=field, value=value):

                def change(d, field=field, value=value):
                    d["events"][0]["results"][0]["host"][field] = value

                self.reject(change)

    def test_changed_cart_and_withdrawal(self):
        def edit(d):
            d["events"][12]["results"][0]["quote"]["bill"].update(
                shipping=4000, total=99000
            )

        def revoked_before_request(d):
            e = d["events"][20]
            e["revoked"] = e["start"]

        def ignore_stock(d):
            d["events"][14]["results"][0]["host"]["status"] = "sent"

        for change in (edit, revoked_before_request, ignore_stock):
            with self.subTest(change=change.__name__):
                self.reject(change)
