import csv
import hashlib
import json
import tempfile
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from optional import change_history as c

LEFT = date(2026, 11, 1)
RIGHT = LEFT + timedelta(days=3)


def row(end, terms=b"discount A", start=LEFT):
    return c.Offer(start, RIGHT + timedelta(days=end), terms)


def evaluate(old, latest, later=None):
    days = {LEFT: old, RIGHT: latest}
    if later is not None:
        days[RIGHT + timedelta(days=1)] = later
    return c.compare(days, [(LEFT, RIGHT)])


class ChangeHistoryTests(unittest.TestCase):
    def test_repeats_do_not_swallow_literals_or_transfer_between_files(self):
        data = [{"x": "null", "y": "a"}, {"x": "", "y": "NO_BODY"}]
        self.assertEqual(
            list(c.restore(data)), [data[0], {"x": "null", "y": "NO_BODY"}]
        )
        with self.assertRaises(ValueError):
            list(c.restore(data[1:]))

    def test_checksum_masked_fields_and_duplicate_branch_key(self):
        base = {
            "file_name": "PromoFull123-002-061-20261101-040000.xml",
            "chainid": "123",
            "storeid": "061",
            "promotionid": "1",
            "promotionupdatetime": "2026-11-01T04:00:00.000",
            "promotionstartdatetime": "2026-11-01T00:00:00.000",
            "promotionenddatetime": "2026-11-27T00:00:00.000",
            "promotionstarthour": "''",
            "promotionendhour": "''",
            "groups": '{"itemcode": "911", "price": "2.10"}',
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "1.csv"
            with path.open("w", newline="") as target:
                writer = csv.DictWriter(target, fieldnames=base)
                writer.writeheader()
                writer.writerows([base, {"promotionid": "2"}])
            with self.assertRaises(ValueError):
                c.read_file(path, "wrong")

            def read():
                return c.read_file(path, hashlib.sha256(path.read_bytes()).hexdigest())

            self.assertEqual(len(read()[LEFT]), 2)
            with path.open("a", newline="") as target:
                csv.DictWriter(target, fieldnames=base).writerow(base)
            with self.assertRaises(ValueError):
                read()

    def test_linkage_and_missing_are_distinct_from_shortening(self):
        old = {(str(i), "P"): row(10) for i in range(1, 7)}
        new = {
            ("2", "P"): row(2, terms=b"discount B"),
            ("3", "P"): row(2, start=RIGHT),
            ("4", "P"): row(-3),
            ("5", "P"): row(2),
            ("6", "P"): row(2),
            ("7", "P"): row(2),
        }
        result = evaluate(old, new)
        self.assertEqual(
            result["by_old_end"]["before"],
            {
                "missing": 1,
                "different_terms": 1,
                "different_start": 1,
                "invalid_dates": 1,
                "shorter": 2,
            },
        )
        self.assertEqual(result["distinct_promotion_id_and_start"]["lost"], 1)
        self.assertEqual(result["before_7d_exclude_old_end_horizon"]["14"]["checks"], 6)

    def test_cutoff_boundary_and_future_start_do_not_enter_early_panel(self):
        old = {("1", "P"): row(0), ("2", "P"): row(1, start=RIGHT), ("3", "P"): row(-3)}
        result = evaluate(old, {k: row(10) for k in old})
        self.assertEqual(
            result["by_old_end"], {"before": {}, "on_or_after": {"longer": 1}}
        )

    def test_next_day_reversal_does_not_leak_into_current_decision(self):
        key = ("1", "1")
        old, latest = {key: row(7)}, {key: row(8)}
        absent = evaluate(old, latest)
        changed_back = evaluate(old, latest, old)
        self.assertEqual(absent["before_whole_days"], changed_back["before_whole_days"])
        self.assertEqual(changed_back["before_whole_days"]["7d_exclude"], {"gained": 1})
        self.assertEqual(changed_back["before_whole_days"]["7d_include"], {"both": 1})
        self.assertEqual(
            changed_back["before_7d_exclude_next_day"]["gained"], {"stale_supported": 1}
        )
        confirmed = evaluate(old, latest, latest)
        self.assertEqual(
            confirmed["before_7d_exclude_next_day"]["gained"], {"fresh_supported": 1}
        )
        self.assertEqual(
            evaluate(old, latest, {})["before_7d_exclude_next_day"]["gained"],
            {"unlinked": 1},
        )

    def test_against_explicit_calendar_day_sets(self):
        old, new = {}, {}
        for a in range(1, 34):
            for b in range(-2, 34):
                key = (str(a), str(b))
                old[key], new[key] = row(a), row(b)
        report = evaluate(old, new)
        for mode in ("exclude", "include"):
            for n in c.LEADS:
                expected = Counter()
                for k, previous in old.items():
                    ends = [previous.end, new[k].end]
                    full_days = [
                        sum(
                            RIGHT + timedelta(days=i) < end
                            or (mode == "include" and RIGHT + timedelta(days=i) == end)
                            for i in range(1, n + 1)
                        )
                        for end in ends
                    ]
                    expected[
                        {
                            (True, True): "both",
                            (True, False): "lost",
                            (False, True): "gained",
                            (False, False): "neither",
                        }[tuple(v == n for v in full_days)]
                    ] += 1
                self.assertEqual(report["before_whole_days"][f"{n}d_{mode}"], expected)
        for h in c.HORIZONS:
            self.assertEqual(
                report["before_7d_exclude_old_end_horizon"][str(h)]["checks"], h * 36
            )

    def test_public_delta_needs_the_watch_snapshot_after_a_gap(self):
        old = {("1", str(i)): row(12) for i in range(5)}
        latest = {
            ("1", "0"): row(1),  # shortened before the last update
            ("1", "1"): row(12, terms=b"new"),
            ("1", "2"): row(12),
            ("1", "3"): row(12),
            ("1", "5"): row(12),  # added, no previous watch
        }
        days = {LEFT: old, RIGHT - timedelta(days=1): latest, RIGHT: latest}
        report = c.compare(days, [(LEFT, RIGHT)])["before_7d_exclude_public_delta"]
        complete = report["from_watch_snapshot"]
        self.assertEqual(complete["checks"], 3)
        self.assertEqual(
            (complete["changed"], complete["added"], complete["removed"]), (2, 1, 1)
        )
        self.assertEqual(complete["missed_lost"], 0)
        self.assertEqual(report["last_step_only"]["checks"], 0)
        self.assertEqual(report["last_step_only"]["missed_lost"], 1)

    def test_report_balances_and_rejects_edits(self):
        report = json.loads(c.OUT.read_bytes())
        c.validate(report)
        self.assertEqual(sum(report["rows_by_day"].values()), 173674)
        self.assertEqual(
            report["main"]["before_whole_days"]["7d_exclude"],
            {"both": 55748, "neither": 20320, "lost": 392, "gained": 782},
        )
        report["main"]["before_7d_exclude_next_day"]["lost"]["fresh_supported"] += 1
        with self.assertRaises(ValueError):
            c.validate(report)
