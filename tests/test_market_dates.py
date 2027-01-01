"""Small calendar controls and algebra checks on the committed WDC date report."""

import json
import unittest

from optional import market_dates as dates
from optional import market_sample as sample
from tools.prepare_catalog import Invalid, apply_policy


def link(*extra):
    terms = {k: iri for iri, k in sample.TERMS.items()}
    terms["type"] = sample.TYPE
    triples = [
        ("P", "type", "Product"),
        ("P", "sku", '"X"'),
        ("P", "offers", "O"),
        ("O", "type", "Offer"),
        ("O", "price", '"1"'),
        ("O", "priceCurrency", '"USD"'),
        ("O", "availability", '"stock"'),
        *extra,
    ]
    rows = [
        (None, s.encode(), terms[k], terms.get(v, v.encode())) for s, k, v in triples
    ]
    [result] = list(dates.links(rows))
    return result


class MarketDateTests(unittest.TestCase):
    def test_one_direct_date_and_no_competing_deadline(self):
        day = ("O", "priceValidUntil", '"2024-03-10"')
        self.assertEqual(link(day, day), ((1, 1, 1, 0), True, "date", "2024-03-10"))
        for extras in (
            (day, ("O", "validThrough", '"2024-03-11"')),
            (day, ("O", "priceValidUntil", '"2024-03-12"')),
            (
                day,
                ("O", "priceSpecification", "S"),
                ("S", "validThrough", '"2024-03-10"'),
            ),
            (("O", "validThrough", '"2024-03-10"'),),
            (("O", "priceValidUntil", '"2024-02-30"'),),
        ):
            self.assertEqual(link(*extras)[2], "other")
        self.assertFalse(link(day, ("O", "priceCurrency", '"CAD"'))[1])

    def test_original_key_and_syntax_are_separate(self):
        stamp = '"2024-05-01T00:00:00Z"'
        for key in ("priceValidUntil", "validThrough"):
            self.assertEqual(link(("O", key, stamp))[2], key)
        for value, zone in (("2024-05-01", None), (stamp.strip('"'), dates.ZONE)):
            item = {
                "@type": "Product",
                "offers": {"@type": "Offer", "priceValidUntil": value},
            }
            with self.assertRaises(Invalid):
                apply_policy(item, zone, False, "0", "USD", "US")

    def test_invented_dst_dates_and_boundary_failures(self):
        for day, shift, duration in (("2024-03-10", 4, 23), ("2024-11-03", 5, 25)):
            end = dates.convert(day)
            self.assertEqual(
                dates.calendar(day, end),
                (f"shift_hours_{shift}", f"day_hours_{duration}"),
            )
        self.assertIsNone(dates.convert("9999-12-31"))
        self.assertIsNone(dates.convert("2024-13-07"))

    def test_archived_controls_and_denominators(self):
        report = json.loads(dates.REPORT.read_bytes())
        original = json.loads(sample.REPORT.read_bytes())
        self.assertEqual(report["zone"], dates.ZONE)
        for scope in ("all", "usd", "without_largest", "usd_without_largest"):
            panel = report[scope]
            c = panel["counts"]
            self.assertEqual(
                c["converted"] + c["zoned_direct"], c["conditional_ceiling"]
            )
            self.assertEqual(
                c["direct_date"],
                c["converted"] + c["compiler_rejected"] + c["reader_rejected"],
            )
            self.assertEqual(
                c["converted"], c["projection_passed"] + c["projection_rejected"]
            )
            self.assertEqual(
                c["converted"], sum(c[f"day_hours_{n}"] for n in (23, 24, 25))
            )
            self.assertEqual(c["converted"], c["shift_hours_4"] + c["shift_hours_5"])
            self.assertLessEqual(c["conditional_ceiling"], c["basic"])
            self.assertLessEqual(c["direct_date"], c["basic_date"])
            self.assertEqual(c["zoned_validThrough"], 0)
            self.assertEqual(
                c["timestamp_projection_passed"], c["zoned_priceValidUntil"]
            )
            self.assertEqual(c["timestamp_projection_rejected"], 0)
            self.assertEqual(panel["unique_dates_projected"], panel["unique_dates"])
            self.assertLessEqual(
                panel["hosts_with_any"]["conditional_ceiling"],
                panel["hosts_with_any"]["basic"],
            )
        for scope, key in (("all", "counts"), ("without_largest", "without_largest")):
            for field in dates.UNITS:
                self.assertEqual(report[scope]["counts"][field], original[key][field])
        self.assertEqual(
            report["usd"]["counts"]["basic_date"],
            original["basic_date_currency"]["USD"]["links"],
        )


if __name__ == "__main__":
    unittest.main()
