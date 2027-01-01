"""Small synthetic DailyWatch fixtures. No archives, measurement runs or downloads."""

import unittest
from collections import Counter
from datetime import date
from io import BytesIO
from itertools import groupby, pairwise, product
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from optional import catch_renew_dailywatch as study
from optional import catch_renew_dailywatch_compute as compute
from optional import catch_renew_dailywatch_prices as prices


def quote(
    code="A", amount="10.00", *, name="Food", shop="S", category="Fresh", offer=""
):
    return [category, "Group", "Type", code, "Brand", name, shop, amount, offer]


class PriceInputs(unittest.TestCase):
    def test_currency_and_lower_median(self):
        self.assertEqual(prices.price("0.01"), 1)
        self.assertEqual(prices.price("19.90"), 1990)
        self.assertEqual(prices.median_low([3, 1, 9, 4]), 3)
        for raw in (
            "",
            "0.00",
            "0",
            "-1.00",
            "NaN",
            "1.2",
            "1.000",
            "1,00",
            "01.00",
            "1e4",
            " 1.00",
            "1.00\n",
        ):
            self.assertIsNone(prices.price(raw), raw)

    def test_literal_only_for_a_two_unit_total(self):
        self.assertEqual(prices.offer(500, ""), 0)
        for prefix in ("Buy 2 item(s) for", "Buy 2 at", "2 for", "2 For"):
            self.assertEqual(prices.offer(500, prefix + " $9.00"), 900)
        self.assertEqual(prices.offer(500, "Buy 2 to save $1.00"), 900)
        self.assertEqual(prices.offer(500, "2 for $10.00"), 1000)
        for text in (
            "2 for $10.01",
            "Buy 2 to save $10.00",
            "Buy 2 to save $10.01",
            "2 for $0.00",
            "Buy 1 get 1 free",
            "3 for $9.00",
            "2 for $8.00 members",
            "2 for $8.00 / 3 for $10.00",
            "2 for 20% off",
            "Buy 2 at $5.00\n",
        ):
            self.assertIsNone(prices.offer(500, text), text)

    def test_key_excludes_duplicate_and_separates_retailers(self):
        stats = Counter()
        result = prices.daily(
            [
                quote(),
                quote(),
                quote(shop="T", offer="members"),
                quote("B", "0.00"),
                quote(""),
            ],
            stats,
        )
        self.assertIsNone(result["S", "A"])
        self.assertIsNone(result["S", "B"])
        self.assertEqual(
            result["T", "A"], (("Fresh", "Group", "Type", "Brand", "Food"), 1000, None)
        )
        self.assertNotIn(("S", ""), result)
        self.assertEqual(
            (stats["duplicates"], stats["noPrice"], stats["noKey"]), (1, 1, 1)
        )

    def test_pinned_archive_selects_last_time_for_day(self):
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            for clock in ("1800", "0900"):
                content = ",".join(prices.HEADER) + "\n" + ",".join(quote(clock)) + "\n"
                archive.writestr(f"dir/20260901-{clock}-pricewatch_en.csv", content)
        folder = MagicMock()
        path = folder.__truediv__.return_value
        path.read_bytes.return_value = data.getvalue()
        with patch.dict(prices.PINS, {"202609": prices.digest(data.getvalue())}):
            chosen = [
                (day, list(rows)) for day, rows in prices.csv_days(folder, "202609")
            ]
            self.assertEqual(chosen, [(date(2026, 9, 1), [quote("1800")])])
            path.read_bytes.return_value += b"x"
            with self.assertRaises(ValueError):
                list(prices.csv_days(folder, "202609"))

    def test_preperiod_grouping_and_identity_breaks(self):
        def sample(_, ym):
            if ym == "202609":
                for i in range(1, 31):
                    rows = [
                        quote("B", "3.00"),
                        quote("A"),
                        quote("C", name="Changed" if i == 2 else "Food"),
                        quote("F", category="Other"),
                        quote("G", shop="T"),
                    ]
                    if i <= 24:
                        rows.append(quote("D"))
                    if i >= 7:
                        rows.append(quote("E"))
                    if i <= 23:
                        rows.append(quote("H"))
                    yield date(2026, 9, i), rows
            elif ym == "202610":
                yield date(2026, 10, 1), [quote(), quote("B", name="Changed")]
                yield date(2026, 10, 3), [quote("A", "1.00"), quote("B", "2.00")]
                yield date(2026, 10, 4), [quote("A")]

        with patch.object(prices, "csv_days", side_effect=sample):
            block = prices.cohort(None, 2026)
        self.assertEqual(block["meta"]["insufficientOverlap"], 1)
        self.assertEqual(block["meta"]["unpaired"], 2)
        self.assertEqual(block["meta"]["test"]["pairIdentityChanged"], 1)
        self.assertEqual(block["meta"]["test"]["pairMissing"], 1)
        self.assertEqual(
            block["pairs"],
            [["S", 2300, 1600, [None, None, [100, 200, 0, 0]] + [None] * 58]],
        )


class ReturnEvidence(unittest.TestCase):
    def test_offer_is_allowed_only_for_doubled_product(self):
        row = [
            "S",
            300,
            400,
            [
                [100, 200, 160, 0],
                None,
                [100, 200, 0, 330],
                [100, 200, None, 0],
                [100, 200, 0, 0],
            ],
        ]
        self.assertEqual(
            study.amounts(row, deals=True),
            (300, [(160, 200), None, None, None, (200, 200)]),
        )
        self.assertEqual(
            study.amounts(row, deals=True, swap=True),
            (400, [None, None, (330, 100), None, (400, 100)]),
        )
        self.assertEqual(study.amounts(row)[1][3], (200, 200))

    def test_part_peaks_cannot_imply_simultaneous_budget_excess(self):
        days = [(80, 20), (20, 80), (50, 50)]
        result = study.measure([days], 100, 2)
        self.assertEqual(result["independentHighFalse"], 1)
        self.assertEqual(result["history"], 0)
        today = study.measure([days[:2]], 100, 1)
        self.assertEqual(
            (today["independentHighFalse"], today["includingTodayFalse"]), (0, 1)
        )

    def test_explicit_entry_windows_for_all_short_paths(self):
        # 0 is a missing day, 1 means exactly on budget, 2 is over.
        for path in product(range(3), repeat=5):
            runs = [list(part) for present, part in groupby(path, bool) if present]
            days = [(1, v) if v else None for v in path]
            actual = study.sequences(days)
            for p in (1, 2, 3, 7):
                for phase in range(p):
                    counts = Counter()
                    for part in runs:
                        visits = [0] + list(range(phase or p, len(part), p))
                        for prev, at in pairwise(visits):
                            counts["plain"] += part[prev] == 2 and part[at] == 1
                        for i in range(1, len(part)):
                            if part[i - 1 : i + 1] != [2, 1]:
                                continue
                            stop = next(
                                (j for j in range(i, len(part)) if part[j] == 2),
                                len(part),
                            )
                            if any(i <= j < stop for j in visits):
                                counts["history"] += 1
                            elif stop == len(part):
                                counts["tail"] += 1
                            else:
                                counts["closed"] += 1
                    measured = study.measure(actual, 2, p, phase)
                    for field in ("plain", "history", "tail", "closed"):
                        self.assertEqual(
                            measured[field], counts[field], (path, p, phase, field)
                        )

    def test_zero_denominator_and_inconsistent_accounting(self):
        empty = study.finish(study.measure([], 100, 7))
        for metric in (
            "gain",
            "dailyCeiling",
            "plainShare",
            "historyShare",
            "tenfold",
            "hundredfold",
        ):
            self.assertIsNone(empty[metric])
        with self.assertRaises(ValueError):
            study.finish(dict(empty, opportunities=1))


class CandidateWork(unittest.TestCase):
    def test_no_cross_gap_pair_and_no_timing(self):
        rows = [
            [
                "S",
                1000,
                2000,
                [[400, 200, 0, 0], None, [200, 100, 0, 0], [210, 100, 0, 0]],
            ]
        ]
        with patch.object(compute, "load", return_value={"cohorts": [{"pairs": rows}]}):
            self.assertEqual(compute.dataset(), [(1000, [(500, 520)])])

    def test_budget_grid_and_strict_crossing_fingerprint(self):
        self.assertEqual(compute.entries(101, 1), [(95, 0)])
        for width in compute.WIDTHS[1:]:
            users = compute.entries(1000, width)
            self.assertEqual(
                sorted(x for x, _ in users),
                [800 + 400 * i // (width - 1) for i in range(width)],
            )
        data = [
            (
                [(90, 0), (110, 1), (100, 2), (100, 3)],
                [(90, 110), (110, 100), (100, 100), (100, 90)],
            )
        ]
        scan, meta = compute.verify(data)
        self.assertEqual(scan, [[2, 3], [0]])
        self.assertEqual((meta["eventDays"], meta["hits"]), (2, 3))
        self.assertEqual(meta["fingerprint"], prices.digest(b"[[0,1,[2,3]],[0,3,[0]]]"))
        for mode in compute.MODES:
            self.assertEqual(
                [sorted(ids) for ids in compute.evaluate(mode, data)], scan
            )
        with self.assertRaises(ValueError):
            compute.evaluate("bad", data)

    def test_reject_mismatched_replay_and_malformed_saved_times(self):
        record = {
            "sources": {"script": "test"},
            "outcomes": {"hits": 3},
            "nanos": {
                str(w): {mode: [20, 30, 40] for mode in compute.MODES}
                for w in compute.WIDTHS
            },
        }
        with (
            patch.object(compute, "OUT") as artifact,
            patch.object(compute, "signature", return_value=record["sources"]),
            patch.object(compute, "outcomes", return_value=(record["outcomes"], {})),
            patch("builtins.print"),
        ):
            artifact.read_bytes.return_value = prices.encode(record)
            compute.verify_file()
            for bad in (
                dict(record, sources={}),
                dict(record, outcomes={"hits": 4}),
                dict(record, nanos={}),
            ):
                artifact.read_bytes.return_value = prices.encode(bad)
                with self.assertRaises(ValueError):
                    compute.verify_file()
            for times in ([True, 1, 1], [1, 0, 1], [1, 1]):
                record["nanos"]["1"]["full"] = times
                artifact.read_bytes.return_value = prices.encode(record)
                with self.assertRaises(ValueError):
                    compute.verify_file()
