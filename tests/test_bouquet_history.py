"""Independent counterexamples for five-observation campaign replay."""

import json
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from optional import bouquet_history as b

START = date(2026, 12, 9)
DAYS = (-7, 0, 2, 9, 16)
K = ("123", "5", "811")


def sale(limit, terms="unchanged"):
    return b.Sale(
        datetime.fromisoformat("2026-12-08"),
        datetime.combine(START + timedelta(days=limit), datetime.min.time()),
        terms,
    )


def sample():
    snapshots = [b.Snapshot(START + timedelta(days=i)) for i in DAYS]
    for s in snapshots:
        s.offers[("123", "5", "99")] = b.Sale(
            datetime.fromisoformat("2026-11-19"),
            datetime.fromisoformat("2027-01-01"),
            "other",
        )
    for s, limit in zip(snapshots[1:], (20, 20, 10, 10)):
        s.offers[K] = sale(limit)
    return snapshots


class Publication(unittest.TestCase):
    def test_paired_date_and_hour(self):
        row = {"promotionenddate": "2026-12-09", "promotionendhour": "19:00:00.000"}
        at = b.stamp(row, "end")
        self.assertEqual(row, {})
        self.assertEqual(sale(5)._replace(end=at).limit, START)
        self.assertEqual(
            sale(5)._replace(end=at + timedelta(microseconds=1)).limit,
            START + timedelta(days=1),
        )
        for mismatch in ("18:00:00", "01:00:00"):
            with self.assertRaises(ValueError):
                b.stamp(
                    {
                        "promotionenddatetime": "2026-12-10T00:00:00",
                        "promotionendhour": mismatch,
                    },
                    "end",
                )

    def test_repeats_conflicts_and_clock_only(self):
        head = "file_name,chainid,storeid,promotionid,itemcode,promotionstartdate,promotionstarthour,promotionenddate,promotionendhour,promotionupdatetime\n"
        raw = (
            head
            + "PromoFull123-5-20261209-1212.xml,123,5,811,990,2026-12-08,19:00,2026-12-12,23:00,20261205\n"
        )
        raw += ",,,,,,,,,20261207\n"
        s, audit = b.parse(raw.encode())
        self.assertEqual(
            (len(s.offers), audit["valid"], audit["excluded_or_repeat"]["duplicate"]),
            (1, 1, 1),
        )
        raw += ",,,,,,,2026-12-13,,\n"
        s, audit = b.parse(raw.encode())
        self.assertIn(K, s.blocked)
        self.assertEqual(audit["valid"], 0)

    def test_no_fetch_for_unknown_sources(self):
        with patch.object(b.subprocess, "check_output") as fetch:
            for name, v in (("../wolt", 748), ("wolt", 700)):
                with self.assertRaises(ValueError):
                    b.fetch(name, v)
            fetch.assert_not_called()


class Paired(unittest.TestCase):
    def test_conditional_on_arrival_and_no_leakage(self):
        v = (20, 20, 10, 10)
        self.assertEqual(
            b.decisions(v, DAYS, 10),
            {"initial": 10, "first": 10, "both": 9, "second_only": 9, "lag1": 10},
        )
        self.assertEqual(
            b.decisions(v, DAYS, 10), b.decisions((20, 20, 10, "absent"), DAYS, 10)
        )
        self.assertEqual(b.decisions((9, 20, 20, 20), DAYS, 10)["second_only"], 8)

    def test_exclude_non_new(self):
        for s, excluded in [(sale(20), "announced"), (None, "ambiguous_prior")]:
            snaps = sample()
            if s:
                snaps[0].offers[K] = s
            else:
                snaps[0].blocked.add(K)
            p = b.collect(snaps)
            self.assertEqual(p["selection"][excluded], 1)
            self.assertEqual(p["selection"]["new"], 0)
        snaps = sample()
        snaps[1].offers[K] = sale(20)._replace(
            start=datetime.fromisoformat("2026-12-02T20:00")
        )
        self.assertEqual(b.collect(snaps)["selection"]["new"], 0)

    def test_reversed_effect(self):
        snaps = sample()
        panel = b.collect(snaps)
        self.assertEqual(b.replay(panel)["counts"]["saved"], 1)
        snaps[4].offers[K] = sale(20)
        result = b.replay(b.collect(snaps))
        self.assertEqual(result["counts"]["early_added"], 1)
        self.assertEqual(result["methods"]["both"]["miss"], 0)
        for s, n in zip(snaps[1:], (10, 10, 20, 10)):
            s.offers[K] = sale(n)
        self.assertEqual(b.replay(b.collect(snaps))["counts"]["lost"], 1)

    def test_distinct_stages_and_missing_validation(self):
        snaps = sample()
        del snaps[4].offers[K]
        counts = b.replay(b.collect(snaps))["counts"]
        self.assertEqual(
            (counts["unknown_moved"], counts["known"], counts["saved"]), (1, 0, 0)
        )
        del snaps[2].offers[K]
        result = b.replay(b.collect(snaps))
        self.assertEqual(result["counts"]["only_D"], 1)
        self.assertEqual(result["counts"]["D_only_after_absent_B"], 1)
        self.assertEqual(result["counts"]["held"], 0)
        snaps[3].offers[K] = sale(12, "changed")
        result = b.replay(b.collect(snaps))
        self.assertEqual(result["counts"]["recover"], 0)
        self.assertEqual(result["stages"]["D"]["terms"], 1)

    def test_group_any_does_not_imply_all(self):
        snaps = sample()
        snaps[0].offers[("123", "6", "99")] = sale(20)
        snaps[1].offers[("123", "6", K[2])] = sale(20)
        panel = b.collect(snaps)
        self.assertEqual(panel["selection"]["new"], 2)
        self.assertEqual(panel["campaigns"]["new"], {"any": 1, "all": 1, "largest": 2})
        self.assertEqual(
            panel["campaigns"]["recover"], {"any": 1, "all": 0, "largest": 1}
        )
        with self.assertRaises(ValueError):
            b.collect(snaps[:4] + [snaps[3]])

    def test_frozen_summary_and_duplicate_vector(self):
        with patch.object(b, "fetch", side_effect=AssertionError):
            report = json.loads(b.OUT.read_bytes())
            totals = b.verify(report)
        p = report["sellers"]["wolt"]["main"]
        self.assertEqual(b.digest(b.OUT.read_bytes()), b.FROZEN)
        for panel, expected in (
            ("main", (4854, 3252, 822, 3295, 609, 8, 842, 739)),
            ("dense", (1293, 442, 183, 445, 158, 0, 305, 291)),
        ):
            x = totals[panel]
            n = x["counts"]
            self.assertEqual(
                (
                    n["new"],
                    x["stages"]["B"]["active"],
                    x["stages"]["D"]["active"],
                    n["recover"],
                    n["known"],
                    n["unknown_moved"],
                    x["campaigns"]["recover_any"],
                    x["campaigns"]["recover_all"],
                ),
                expected,
            )
            self.assertEqual(n["moved"], 0)
            self.assertTrue(all(v["miss"] == 0 for v in x["methods"].values()))
        p["summary"]["counts"]["recover"] += 1
        with self.assertRaises(ValueError):
            b.verify(report)
        p["vectors"].append(p["vectors"][0])
        with self.assertRaises(ValueError):
            b.replay(p)

    def test_item_conflict_is_not_same_conditions(self):
        snaps = sample()
        snaps[2].offers[K] = sale(20, "other")._replace(item_set="different")
        p = b.collect(snaps)
        self.assertEqual(p["changed_items_with_other_terms"]["B"], 1)
        self.assertEqual(b.replay(p)["counts"]["D_only_after_other_terms"], 1)
        self.assertEqual(b.replay(p)["counts"]["held"], 0)

    def test_masked_survival_does_not_authorize_forward_shift(self):
        snaps = sample()
        snaps[2].offers[K] = sale(9)
        result = b.replay(b.collect(snaps))
        self.assertEqual(result["counts"]["both"], 1)
        self.assertEqual(result["counts"]["held"], 0)
