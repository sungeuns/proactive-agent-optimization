"""Invented WDC pages and frozen aggregate consistency. No external data needed."""

import json
import unittest

from optional import market_starts as audit


def quad(subject, name, obj, protocol="https"):
    prefix = f"<{protocol}://schema.org/"
    predicate = audit.sample.TYPE if name == "type" else (prefix + name + ">").encode()
    if name == "type":
        obj = prefix + obj + ">"
    return b"page", subject.encode(), predicate, obj.encode()


TYPED = [
    quad("p", "type", "Product"),
    quad("p", "offers", "o"),
    quad("o", "type", "Offer", "http"),
    quad("o", "availability", '"state"'),
    quad("o", "price", '"400"'),
    quad("o", "priceCurrency", '"USD"'),
]
BASIC = TYPED + [quad("p", "sku", '"private-code"')]
ZONED = '"2030-07-10T13:30:00+09:00"'


class HistoricalStarts(unittest.TestCase):
    def test_no_conflation_or_page_leakage(self):
        other = [
            quad("o", "availabilityStarts", ZONED),
            quad("o", "priceValidUntil", '"2024-11-01"'),
            quad("p", "validFrom", ZONED),
            quad("spec", "validFrom", ZONED),
        ]
        result = audit.report(
            [(b"h", BASIC + other), (b"h", [quad("o", "validFrom", ZONED)])]
        )
        self.assertEqual(result["raw_terms"]["validFrom"], 3)
        link = result["links"]
        self.assertEqual(link["links"], 1)
        self.assertEqual(link["valid_from"], 0)
        self.assertEqual(link["availability_starts_offset"], 1)
        self.assertEqual(link["basic_expiry_without_start"], 1)
        self.assertEqual(link["basic_availability_starts"], 1)

    def test_spec_price_scope(self):
        timed = BASIC + [
            quad("o", "priceSpecification", "n"),
            quad("n", "validFrom", ZONED),
        ]
        a = audit.report([(b"h", timed)])["links"]
        self.assertEqual(a["spec_start"], 1)
        self.assertEqual(a["basic_start_offset"], 1)
        self.assertEqual(a["offer_start"], 0)
        self.assertEqual(a["start_on_priced_node_offset"], 0)
        timed += [quad("n", "price", '"400"'), quad("n", "priceCurrency", '"USD"')]
        b = audit.report([(b"h", timed)])["links"]
        self.assertEqual(b["start_on_priced_node_offset"], 1)
        self.assertEqual(b["basic_start_on_priced_node"], 1)
        self.assertEqual(b["start_and_end_offset"], 0)

    def test_precision_groups(self):
        for term, kind in (
            ('"2024-02-30"', "no_parse"),
            ('"2024-04-25"^^<http://www.w3.org/2001/XMLSchema#date>', "date"),
            ('"2024-05-01 12:00:00"', "local"),
            (ZONED, "offset"),
        ):
            rows = BASIC + [
                quad("o", "validFrom", term, "http"),
                quad("o", "validThrough", ZONED),
            ]
            link = audit.report([(b"h", rows)])["links"]
            self.assertEqual(link["start_" + kind], 1)
            self.assertEqual(link["start_and_end_offset"], int(kind == "offset"))
        rows += [
            quad("o", "validFrom", '"2024-02-02"'),
            quad("o", "validFrom", '"2024-03-03"'),
        ]
        result = audit.report([(b"h", rows)])
        self.assertEqual(result["links"]["start_offset"], 1)
        self.assertEqual(result["links"]["start_date"], 0)
        self.assertEqual(result["direct_dates"]["distinct_starts"], 0)

    def test_calendar_buffer_and_paired_dates(self):
        pages = [
            (
                b"h",
                BASIC
                + [
                    quad("o", "validFrom", '"' + a + '"'),
                    quad("o", "validThrough", '"' + b + '"'),
                ],
            )
            for a, b in (
                ("2024-10-01", "2024-10-31"),
                ("2024-10-02", "2024-11-02"),
                ("2024-10-17", "2024-10-16"),
                ("2024-10-18", "2024-10-18"),
            )
        ]
        result = audit.report(pages)
        day = result["direct_dates"]
        self.assertEqual(day["start_earlier"], 1)
        self.assertEqual(day["start_overlap_or_boundary"], 2)
        self.assertEqual(day["start_later"], 1)
        self.assertEqual(day["gap_0_to_30_days"], 2)
        self.assertEqual(day["gap_over_30_days"], 1)
        self.assertEqual(day["end_before_start"], 1)
        self.assertEqual(result["links"]["basic_start_date_near_crawl"], 2)
        self.assertEqual(result["distinct_host_sku_with_any"]["valid_from"], 1)

    def test_repeated_edges_skus_and_private_output(self):
        repeated = BASIC + [quad("o", "validFrom", ZONED)]
        result = audit.report(
            [
                ("private-host", repeated * 3),
                ("private-host", repeated),
                ("another-host", repeated),
                ("another-host", TYPED),
                ("another-host", TYPED + [quad("p", "sku", '""')]),
                ("another-host", BASIC + [quad("o", "sku", '"second"')]),
            ]
        )
        self.assertEqual(
            result["sku_coverage"],
            {"single_literal": 3, "multiple": 1, "empty_or_nonliteral": 1, "absent": 1},
        )
        self.assertEqual(result["raw_terms"]["validFrom"], 5)
        self.assertEqual(result["links"]["valid_from"], 3)
        self.assertEqual(result["hosts_with_any"]["valid_from"], 2)
        self.assertEqual(result["distinct_host_sku_with_any"]["valid_from"], 2)
        self.assertEqual(result["largest_contributor_per_metric"]["valid_from"], 2)
        self.assertNotIn("private-", json.dumps(result))

    def test_archived_aggregates(self):
        result = json.loads(audit.REPORT.read_bytes())
        base = json.loads(audit.sample.REPORT.read_bytes())
        self.assertEqual(result["release"], base["release"])
        counts = result["links"]
        for k in ("links", "basic", "expiry", "offset", "basic_expiry", "basic_offset"):
            self.assertEqual(counts[k], base["counts"][k])
            self.assertEqual(result["hosts_with_any"][k], base["hosts_with_any"][k])
        self.assertEqual(sum(result["sku_coverage"].values()), counts["links"])
        self.assertEqual(counts["valid_from"], 359)
        self.assertEqual(counts["valid_from"], counts["start_date"])
        self.assertEqual(counts["basic_start"], 41)
        self.assertEqual(counts["basic_start"], counts["basic_start_date_before_crawl"])
        self.assertEqual(
            counts["basic_expiry_without_start"] + counts["basic_start_with_expiry"],
            counts["basic_expiry"],
        )
        self.assertEqual(result["hosts_with_any"]["valid_from"], 1)
        self.assertEqual(result["direct_dates"]["gap_over_30_days"], 359)
        self.assertEqual(result["distinct_host_sku_with_any"]["basic"], 27220)
        self.assertEqual(result["exploratory"]["counts"]["links"], 15755)
        self.assertEqual(result["exploratory"]["counts"]["valid_from"], 0)
        self.assertEqual(result["exploratory"]["part"], 0)
        self.assertNotIn(0, audit.sample.PARTS)
