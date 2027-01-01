"""Offline tests of aggregate accounting, using invented strings only."""

import io
import json
import unittest
from decimal import Decimal
from zipfile import ZipFile

from optional.perk_catalog import (
    COLUMNS,
    DIGESTS,
    OUT,
    TYPES,
    analyze,
    changes,
    ingest,
    metrics,
    parse,
    verify_sql,
)


def sample(d=1, **fields):
    row = dict.fromkeys(COLUMNS, "")
    row.update(
        source_site="demo.invalid",
        source_url="https://demo.invalid/test",
        title="Example",
        promo_code="Fictional",
        collect_date=f"2020-01-{d:02d}",
        discount_type="percent",
        discount_value="10",
    )
    row.update(fields)
    return row


class PromoTests(unittest.TestCase):
    def test_date_and_value_boundaries(self):
        group = [
            parse(sample(valid_until="2020-01-01", discount_value="100")),
            parse(sample(valid_until="20200102", discount_value="100.1")),
            parse(
                sample(
                    2,
                    valid_until="2020-01-01",
                    discount_type="fixed",
                    discount_value="0",
                )
            ),
            parse(
                sample(
                    3,
                    valid_until="2020-01-04",
                    discount_type="free_shipping",
                    discount_value="12",
                )
            ),
        ]
        nums = metrics(group)
        for field in ("past", "today", "future", "date_invalid", "scalar"):
            self.assertEqual(nums[field], 1)
        self.assertEqual(nums["scalar_type_missing"], 2)
        self.assertEqual(nums["number_non_scalar"], 3)
        with self.assertRaises(ValueError):
            parse(sample(discount_value="NaN"))

    def test_condition_signals(self):
        row = parse(
            sample(
                title="Get 20% off, free standard shipping on orders over $1,200.50",
                description="Members only. UP TO $40. Excludes add-ons.",
            )
        )
        self.assertEqual(row.minima, {Decimal("1200.50")})
        self.assertEqual(
            row.flags, {"floor", "shipping", "audience", "upto", "exceptions"}
        )
        txt = parse(sample(title="Buy two get one, no code needed", promo_code=""))
        self.assertIn("units", txt.flags)
        nums = metrics([row, txt])
        self.assertEqual(nums["uncoded_mentions"], 1)
        self.assertEqual(nums["uncoded_without_denial"], 0)
        self.assertEqual(nums["shipping_extra"], 1)
        self.assertNotIn(row.code, json.dumps(analyze([row, txt])))

    def test_linkage_counts(self):
        rows = [
            sample(),
            sample(2, title=" example "),
            sample(3, title="New text"),
            sample(4, title="New text on orders of $20"),
            sample(5, title="New text on orders of $25"),
            sample(6, valid_until="2020-01-09"),
            sample(7, discount_value="15", source_url="https://demo.invalid/other"),
        ]
        summary = analyze([parse(row) for row in reversed(rows)])
        verify_sql(rows, summary)
        c = summary["changes"]
        self.assertEqual(c["same_code"], 6)
        self.assertEqual(c["numeric_change"], 1)
        self.assertEqual(c["numeric_or_dates"], 2)
        self.assertEqual(c["marker_only"], 2)
        self.assertEqual(c["floor_both"], 1)
        self.assertEqual(c["words_only"], 1)
        self.assertEqual(c["any"], 5)
        self.assertEqual(summary["changes_stable_url"]["same_code"], 5)
        self.assertEqual(summary["first"]["end"], 0)
        summary["all"]["coded"] += 1
        with self.assertRaises(ValueError):
            verify_sql(rows, summary)

    def test_no_bridge_over_absence_or_ambiguous_keys(self):
        rows = [
            parse(x)
            for x in (
                sample(),
                sample(3),
                sample(4, promo_code="fictional"),
                sample(5, promo_code=""),
                sample(6, promo_code=""),
                sample(7),
                sample(8, source_site="other.invalid"),
            )
        ]
        c = changes(rows)
        self.assertEqual(c.get("same_code", 0), 0)
        self.assertEqual(c["unpaired"], 3)
        self.assertEqual(c["arrive"], 2)
        self.assertEqual(c["gone"], 2)
        with self.assertRaises(ValueError):
            analyze([rows[0], parse(sample(promo_code=" Fictional "))])

    def test_content_hash_checked_before_reading_rows(self):
        buf = io.BytesIO()
        with ZipFile(buf, "w") as doc:
            doc.writestr("history/promo_2020-01-01.csv", "not a row")
            doc.writestr("analytics/daily_stats.csv", "not a row")
        with self.assertRaises(ValueError):
            ingest(buf, 120)

    def test_historical_totals(self):
        data = json.loads(OUT.read_bytes())
        self.assertEqual(set(data), set(map(str, DIGESTS)))
        for version, rows, codes, distinct, linked in [
            (120, 12767, 472, 51, 385),
            (210, 15337, 2031, 195, 1749),
        ]:
            x = data[str(version)]
            self.assertEqual(x["source"]["sha256"], DIGESTS[version])
            self.assertEqual(x["source"]["stats_overlap"], x["source"]["days"])
            self.assertEqual(x["all"]["rows"], rows)
            self.assertEqual(x["coded"]["rows"], codes)
            self.assertEqual(x["coded_first"]["rows"], distinct)
            self.assertEqual(x["changes"]["same_code"], linked)
            for key in (
                "rows",
                "coded",
                "past",
                "end",
                "term_signal",
                "scalar",
                "shipping",
            ):
                for split in ("by_site", "by_type"):
                    self.assertEqual(
                        sum(g[key] for g in x[split].values()), x["all"][key]
                    )
            for split in ("all", "first", "coded", "coded_first"):
                m = x[split]
                self.assertEqual(sum(m[k] for k in TYPES), m["rows"])
                self.assertEqual(m["past"] + m["today"] + m["future"], m["end"])
            c = x["changes"]
            self.assertEqual(c["same_code"] + c["arrive"] + c["unpaired"], codes)
            for key in ("changes", "changes_stable_url"):
                y = x[key]
                self.assertEqual(
                    y["numeric_or_dates"] + y["marker_only"] + y["words_only"], y["any"]
                )
                self.assertLessEqual(y["any"], y["same_code"])
