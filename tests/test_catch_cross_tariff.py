"""Consumer-priced intervals, sparse restarts and device-only plans."""

import json
import tempfile
import unittest
from copy import deepcopy
from decimal import Decimal
from itertools import product
from pathlib import Path
from unittest.mock import patch

from optional import catch_cross_tariff as t


class TestTariff(unittest.TestCase):
    def test_half_hour_clock_and_signed_prices(self):
        row = {
            "valid_from": "2025-01-01T00:00:00Z",
            "valid_to": "2025-01-01T00:30:00Z",
            "value_exc_vat": Decimal("-0.01"),
            "value_inc_vat": Decimal("-0.0105"),
            "payment_method": None,
        }
        with patch.object(t, "SLOTS", 1):
            self.assertEqual(t.rates([row]), [-105])
            for rows in (
                [],
                [row, row],
                [{**row, "valid_from": "2025-01-01T00:01:00Z"}],
                [{**row, "valid_to": "2025-01-01T00:31:00Z"}],
                [{**row, "payment_method": "other"}],
                [{**row, "value_exc_vat": 0}],
                [{**row, "value_inc_vat": True}],
            ):
                with self.assertRaises(ValueError):
                    t.rates(rows)

    def test_archive_must_be_missing_and_fetch_explicit(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(t, "RAW", Path(folder)),
            patch.object(t.subprocess, "check_output") as request,
        ):
            file = t.RAW / "2025-1.json"
            with self.assertRaises(FileNotFoundError):
                list(t.read_pages())
            file.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                list(t.read_pages(fetch=True))
            request.assert_not_called()
            self.assertEqual(file.read_bytes(), b"bad")

    def test_preloaded_response_is_the_only_unexpired_arm(self):
        curve = [3] * 6 + [2, -2]
        prefix = t.packet(curve[:7])
        expected, reviews = t.assess(prefix, curve, 0, 6, 45)
        self.assertEqual(210, expected)
        self.assertEqual(210, reviews.pop("advance"))
        self.assertEqual({None}, set(reviews.values()))
        self.assertEqual(prefix, t.packet(curve[:-1]))

    def test_peak_eligibility_and_exact_entry_can_differ(self):
        prices = [4, 3, 3, 2, 2, 1, 1]
        msg = t.packet(prices)
        self.assertEqual(msg["bands"], [(150, 2), (90, 3), (30, 4)])
        expected, answers = t.assess(msg, prices, 1, 6, 0)
        self.assertEqual(expected, 150)
        self.assertEqual(answers["peak"], 30)
        self.assertEqual(answers["bands"], 150)
        self.assertEqual(answers["full"], 150)
        self.assertEqual(answers["advance"], 150)

    def test_reentry_after_hidden_price_rise(self):
        path = [1, 1, 1, 3, 3, 2, 1]
        expected, answers = t.assess(t.packet(path), path, 2, 6, 0)
        self.assertEqual(expected, 150)
        self.assertIsNone(answers["seen"])
        self.assertIsNone(answers["previous"])
        self.assertEqual(answers["bands"], 150)
        self.assertIsNone(t.truth([1] * 7, 2, 180))

    def test_exactly_three_hours_old(self):
        path = [1] + [0] * 7
        self.assertEqual(t.truth(path, 0, 209), 30)
        self.assertIsNone(t.truth(path, 0, 210))
        self.assertFalse(t.packet(path)["bands"])

    def test_private_appointments_and_changed_permission(self):
        prices = [1, 0, 0, 1, -2, -1, 0] + [1] * 37
        self.assertEqual(t.appointments(prices, 0), ((30, 30), (120, 150)))
        good = {"active": True, "handled": False}
        self.assertTrue(t.due(prices, 0, 30, 30, **good))
        self.assertTrue(t.due(prices, 0, 120, 150, **good))
        for n in (29, 31, 180):
            self.assertFalse(t.due(prices, 0, 30, n, **good))
        self.assertFalse(t.due(prices, 0, 30, 30, active=False, handled=False))
        self.assertFalse(t.due(prices, 0, 30, 30, active=True, handled=True))
        self.assertFalse(t.due([1] * 44, 0, 30, 30, **good))
        self.assertFalse(t.due(prices, -1, 30, 30, **good))
        self.assertEqual(t.appointments([1] + [0] * 43, 0), ((30, 209),))
        self.assertEqual(t.appointments([1] * 42 + [0, 0], 0), ((1260, 1260),))
        self.assertEqual(t.appointments([0] * 44, 0), ())
        for day in (prices[:-1], [False] * 44):
            with self.assertRaises(ValueError):
                t.appointments(day, 0)

    def test_caches_match_a_flat_reference(self):
        for values in product((-1, 0, 1), repeat=6):
            day = list(values) * 7 + [1, 0]
            good = {
                i for i in range(1, 43) if day[i - 1] > 0 and max(day[i : i + 2]) <= 0
            }
            self.assertEqual(good, {start // 30 for start, _ in t.appointments(day, 0)})
            for h in t.HORIZONS:
                counts = t.rolling_cache(day, 0, h)
                self.assertEqual(counts["hour"], len(good))
                self.assertEqual(counts["reads"], 1 + 42 // h)
                self.assertEqual(counts["cells"], 43 + counts["reads"])

    def test_mistaken_short_and_late_cases_are_separate(self):
        day = [2] * 44
        day[6] = 1
        day[11:13] = [1, 1]
        day[14:16] = [1, 1]
        f = t.opportunities(day, 1)
        self.assertEqual(f["starts"], 3)
        self.assertEqual(f["sparse_overclaim"], 2)
        self.assertEqual(f["premature_short"], 1)
        self.assertEqual(f["late_sparse_review"], 1)
        self.assertEqual(f["no_sparse_review"], 1)
        self.assertEqual(f["eligible_hour"], 2)
        self.assertEqual(f["sparse_next"], 0)

    def test_sealed_aggregate(self):
        with patch.object(t.subprocess, "check_output") as req:
            d = t.read()
            req.assert_not_called()
        self.assertEqual(d["input"]["periods"], 17520)
        self.assertEqual(d["caps"]["15"]["events"]["eligible_hour"], 217)
        altered = deepcopy(d)
        altered["caps"]["15"]["events"]["advance_dense"] -= 1
        with self.assertRaises(ValueError):
            t.check(altered)
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(t, "FILE", Path(folder) / "d.json"),
        ):
            t.FILE.write_text(json.dumps(d))
            with self.assertRaises(ValueError):
                t.read()
