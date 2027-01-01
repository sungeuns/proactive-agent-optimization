"""No original data or network. Check replay and one-day gap semantics."""

import hashlib
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import twin_panel as p


class Wire(unittest.TestCase):
    def test_choose_after_compression_ties_keep_full(self):
        records = [
            {"bytes": {"html_full": [80, a], "html_delta": [90, b]}}
            for a, b in [(60, 60), (100, 10), (40, 90)]
        ]
        self.assertEqual(
            p.adaptive(records, "html"),
            {
                "gzip": 110,
                "gzip_later": 50,
                "full_days": 2,
                "full_days_later": 1,
                "delta_days": 1,
            },
        )

    def test_first_day_cohort_keeps_later_gaps_and_excludes_late_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            text = (
                "date,premise_code,item_code,price\n"
                "2025-01-01,10,1,1.75\n2025-01-01,2,1,2.15\n"
                "2025-01-02,3,1,1.66\n2025-01-03,2,1,1.50\n"
            )
            (root / "pricecatcher_2025-01.csv").write_bytes(text.encode())
            with (
                patch.object(p, "DAYS", 3),
                patch.object(p, "SOURCES", root),
                patch.dict(
                    p.PINS, {"2025-01": hashlib.sha256(text.encode()).hexdigest()}
                ),
            ):
                data = list(p.observed("2025-01"))
                self.assertEqual(data, [(2, {1: 215, 2: 175}), (1, {}), (1, {1: 150})])
                audit = p.replay(data)
                self.assertEqual(audit["daily"][-1]["counts"]["down"], 0)
                self.assertEqual(audit["daily"][-1]["counts"]["added"], 1)
                self.assertEqual(audit["losses"][0]["bridge_not_next_day_drops"], 1)

    def test_actual_roundtrips_and_unchanged_rows(self):
        before = {1: 130, 2: 200, 3: 100}
        current = {2: 180, 3: 100, 4: 200}
        delta = p.difference(before, current)
        self.assertEqual(delta, {1: None, 2: 180, 4: 200})
        for way in p.WAYS:
            sizes, decoded, restored = p.transfer(way, 2, before, current, delta)
            self.assertEqual(restored, current)
            self.assertEqual(decoded[1], int(way.endswith("delta")))
            self.assertGreater(min(sizes), 0)
            _, _, again = p.transfer(way, 3, current, current, {})
            self.assertEqual(again, current)
        self.assertEqual(before, {1: 130, 2: 200, 3: 100})

    def test_gap_refuses_patch_and_full_response_purges_prior(self):
        stale = {1: 100}
        for fmt in ("html", "json"):
            patch_message = p.decode(fmt, p.encode(fmt, 3, 2, {2: 110}))
            with self.assertRaises(ValueError):
                p.apply(patch_message, stale, 1, 3)
            full = p.decode(fmt, p.encode(fmt, 3, 0, {2: 110}))
            self.assertEqual(p.apply(full, stale, 1, 3), {2: 110})

    def test_ambiguous_or_broken_instructions(self):
        for msg in (
            (2, 1, [[1, 1], [1, 2]]),
            (2, 1, [[1, 100]]),
            (2, 1, [[2, None]]),
            (2, 0, [[1, None]]),
            (2, 0, [[1, False]]),
            (2, 0, [[2, -1]]),
            (3, 1, [[1, 100]]),
        ):
            with self.assertRaises(ValueError):
                p.apply(msg, {1: 100}, 1, 2)

    def test_price_fall_may_vanish_or_be_absent_or_persist(self):
        row = p.gap(
            2,
            {1: 100, 2: 100, 3: 100, 4: 100},
            {1: 99, 2: 98, 3: 95, 4: 130},
            {1: 100, 3: 95, 4: 120},
        )
        self.assertEqual(row["missed_on_day"], 3)
        for name in (
            "still_lower_next",
            "absent_next",
            "rebounded_next",
            "unconfirmed_next",
            "bridge_not_next_day_drops",
            "next_day_drops_not_bridged",
        ):
            self.assertEqual(row[name], 1)

    def test_charge_lost_attempt_and_distinguish_replacement_from_extra_read(self):
        days = [
            {"bytes": {"json_full": [100, 60], "json_delta": [100, n]}}
            for n in [60, 3, 5, 2]
        ]
        values = p.costs(days, "json_delta", 2)
        self.assertEqual(values["gzip"], 70)
        self.assertEqual(values["gzip_later"], 10)
        self.assertEqual(values["sent_gzip"], 125)
        self.assertEqual(values["received_gzip"], 122)
        self.assertEqual(values["sent_if_gap_found_late_gzip"], 130)
        self.assertEqual(p.costs(days, "json_full", 2)["sent_gzip"], 240)


class Aggregate(unittest.TestCase):
    def test_fixed_report_and_13_alternatives_use_no_raw_inputs(self):
        with patch.object(p, "observed", side_effect=AssertionError):
            report = p.verify()
        pooled = report["pooled"]
        self.assertEqual(pooled["enrolled"], 145753)
        self.assertEqual(pooled["observations"]["down"], 99569)
        self.assertEqual(pooled["loss"]["confirmed_down"], 90589)
        self.assertEqual(len(report["sensitivity"]), 13)
        costs = pooled["methods"]["json_delta"]
        self.assertEqual(
            costs["sent_gzip"] - costs["lost_gzip"], costs["received_gzip"]
        )

    def test_invalid_counts_do_not_pass_recalculation(self):
        inputs = p.verify()["months"]
        for modify in (
            lambda m: m.update(sha256="changed"),
            lambda m: m["daily"][0]["counts"].update(current=3),
            lambda m: m["daily"][1]["counts"].update(removed=-1),
            lambda m: m["losses"][0].update(missed_on_day=2),
        ):
            records = deepcopy(inputs)
            modify(records["2025-07"])
            with self.assertRaises(ValueError):
                p.table(records)
