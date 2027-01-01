import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from optional import return_history as h

KEY = ("123", "002", "001")
START = date(2026, 9, 1)
FILE = h.PATTERN.fullmatch("PromoFull123-000-002-20260901-043022.xml")


def sample(day, end=20, terms=b"A"):
    return h.Snapshot(
        date(2026, 9, day), 1, {KEY: h.c.Offer(START, date(2026, 9, end), terms)}
    )


def item(amount="9.95", code="1234"):
    return {"itemcode": code, "discountedprice": amount, "minqty": "2"}


def row(**kwargs):
    return {
        "chainid": KEY[0],
        "storeid": KEY[1],
        "promotionid": KEY[2],
        "promotionstartdate": "2026-09-01",
        "promotionenddate": "2026-09-20",
        "promotionitems": json.dumps({"promotionitem": item()}),
        **kwargs,
    }


class ReturnHistoryTests(unittest.TestCase):
    def test_distinct_dates_and_common_stores_required(self):
        a, b, z = sample(1), sample(5), sample(6)
        with self.assertRaises(ValueError):
            h.score(a, z, z)
        b.offers.clear()
        with self.assertRaises(ValueError):
            h.score(a, b, z)

    def test_old_end_is_strict_and_last_step_misses_both_directions(self):
        for a_end, z_end, kind in ((13, 14, "gained"), (14, 13, "lost")):
            stats = h.score(sample(1, a_end), sample(5, z_end), sample(6, z_end))
            self.assertEqual(stats["from_watch"]["checks"], 1)
            self.assertEqual(stats["last_step"]["checks"], 0)
            self.assertEqual(stats["whole_days"]["7d_exclude"]["missed_" + kind], 1)
            self.assertEqual(stats["whole_days"]["7d_include"][kind], 0)
        self.assertEqual(h.score(sample(1, 6), sample(5), sample(6))["all_watches"], 0)
        self.assertEqual(
            h.score(sample(1, 13), sample(5, 13), sample(6, 14))["whole_days"][
                "7d_exclude"
            ]["missed_gained"],
            0,
        )

    def test_blank_top_level_only_in_sensitivity(self):
        a, b, z = (h.Snapshot(date(2026, 9, d)) for d in (1, 5, 6))
        h.decode(row(), a, FILE)
        h.decode(row(discountrate="''"), b, FILE)
        h.decode(row(discountrate="''"), z, FILE)
        self.assertEqual(h.score(a, b, z)["linked"], 0)
        self.assertEqual(h.score(a, b, z, normalize=True)["linked"], 1)
        for params in (
            {"discountrate": "0"},
            {
                "discountrate": "''",
                "promotionitems": json.dumps({"promotionitem": item("5.00")}),
            },
        ):
            z = h.Snapshot(date(2026, 9, 6))
            h.decode(row(**params), z, FILE)
            self.assertEqual(h.score(a, b, z, normalize=True)["linked"], 0)

    def test_duplicate_conflict_and_missing_item_always_excluded(self):
        a, b, z = sample(1), h.Snapshot(date(2026, 9, 5)), sample(6)
        h.decode(row(), b, FILE)
        h.decode(row(), b, FILE)
        self.assertEqual(b.reasons["duplicate"], 1)
        h.decode(row(promotionenddate="2026-09-11"), b, FILE)
        self.assertEqual(h.score(a, b, z)["all_watches"], 0)
        self.assertEqual(h.score(a, b, z)["last_step"]["full_scan_rows"], 4)
        b = h.Snapshot(date(2026, 9, 5))
        h.decode(row(), b, FILE)
        h.decode(row(promotionitems="''"), b, FILE)
        self.assertIn(KEY, b.blocked)

    def test_latest_day_per_file_and_real_update_before_filename(self):
        data = row(
            promotionupdatetime="2026-08-22T00:00:00.000",
            file_name="PromoFull123-002-202609010730.xml",
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "1.csv"
            with path.open("w", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=data)
                writer.writeheader()
                writer.writerow(data)
                writer.writerow(
                    {"file_name": "PromoFull123-000-002-20260902-064501.gz.xml"}
                )
            current = csv.field_size_limit()
            snap, meta = h.latest(path)
            self.assertEqual(csv.field_size_limit(), current)
            self.assertEqual(snap.day, date(2026, 9, 2))
            self.assertEqual(meta["archive_rows"], 2)
            self.assertEqual(meta["latest_day_rows"], 1)

    def test_partial_item_overlap_cannot_count_as_same_offer(self):
        a, b, z = sample(1), sample(5, terms=b"B"), sample(6, terms=b"B")
        a.prices[KEY] = h.prices(json.dumps({"promotionitem": item()}))
        z.prices[KEY] = h.prices(
            json.dumps({"promotionitem": [item("10"), item(code="444")]})
        )
        stat = h.score(a, b, z)
        p = stat["posthoc_prices_in_different_terms"]
        self.assertEqual(p["any_shared_missed"], 1)
        self.assertEqual(p["missed_higher"], 1)
        self.assertEqual(p["same_item_rules"], 0)
        self.assertEqual(stat["linked"], 0)
        for items in ([item(), item()], item("0"), item("NO_BODY")):
            self.assertFalse(h.prices(json.dumps({"promotionitem": items})))

    def test_unrecognized_item_formats_do_not_affect_deadline_replay(self):
        for raw in (
            "[]",
            "null",
            '{"promotionitems":null}',
            '{"promotionitem":[null]}',
            '{"promotionitem":{"itemcode":"1","discountedprice":null}}',
        ):
            self.assertEqual(h.prices(raw), {})

    def test_report_and_predeclared_negative_controls(self):
        report = json.loads(h.OUT.read_bytes())
        h.validate(report)
        stats = report["sellers"]
        self.assertEqual(sum(s["all_watches"] for s in stats.values()), 5400)
        self.assertEqual(sum(s["linked"] for s in stats.values()), 2235)
        self.assertEqual(sum(s["changed_campaigns"] for s in stats.values()), 3)
        self.assertEqual(
            stats["citymarketshops"]["posthoc_normalize_empty_top_rate"]["linked"], 1808
        )
        stats["kingstore"]["whole_days"]["7d_exclude"]["lost"] = 1
        with self.assertRaises(ValueError):
            h.validate(report)
