"""Independent replay checks for drop-triggered offers with delayed verification."""

import unittest
from collections import Counter
from itertools import pairwise, product
from unittest.mock import patch
from xml.etree import ElementTree

from optional import catch_cross_fuel as f


def stamp(hour):
    return f.station.instant(f"2025-04-03T{hour:02}:00:00")


def place(*events):
    root = ElementTree.Element("pdv")
    for kind, hour, value in events:
        t = f"2025-04-03T{hour:02}:00:00"
        if kind == "prix":
            ElementTree.SubElement(
                root, "prix", nom="Gazole", id="1", maj=t, valeur=value
            )
        else:
            end = f"2025-04-03T{value:02}:00:00" if value is not None else ""
            ElementTree.SubElement(root, kind, id="1", debut=t, fin=end)
    return root


class Fuel(unittest.TestCase):
    def test_report_tables(self):
        rows = []
        for line in (
            (f.ROOT / "research/catch-cross-fuel.ko.md").read_text().splitlines()
        ):
            if line.startswith("| ") and " ---" not in line:
                rows.append([field.strip() for field in line.strip("|").split("|")])
        years = f.read()["years"]
        keys = sorted(years)
        annual = [years[year]["all"] for year in keys]
        for record, metric in zip(
            rows[1:8],
            (
                "stations",
                "ambiguous",
                "diesel",
                "considered",
                "boundary",
                "missing",
                "eligible",
            ),
            strict=True,
        ):
            self.assertEqual(record[1:], [f"{data[metric]:,}" for data in annual])
        self.assertEqual(
            rows[8][1:],
            [
                f"{d['multiple']:,} ({100 * d['multiple'] / d['eligible']:.2f}%)"
                for d in annual
            ],
        )
        self.assertEqual(rows[9][1:], [f"{d['over_two']:,}" for d in annual])
        self.assertEqual(
            rows[10][1:], [f"{d['multiple_sites']:,} / {d['sites']:,}" for d in annual]
        )
        future, scores, caps = [], [], []
        for year in keys:
            for lag in f.DELAYS:
                row = years[year]["all"]["delay"][str(lag)]
                prefix = [year, f"{lag // 60}분" if lag else "즉시"]
                if lag:
                    future.append(
                        prefix
                        + [
                            f"{row[k]:,}"
                            for k in ("steady", "changed", "blocked", "multiple_steady")
                        ]
                    )
                scores.append(
                    prefix
                    + [f"{row['steady']:,}"]
                    + [
                        f"{row['scores'][a][-1]:,}"
                        for a in ("file", "previous", "peak", "two", "steps", "delta")
                    ]
                )
            for discount in f.DISCOUNTS:
                table = years[year]["all"]["delay"]["3600"]["fixed"][str(discount)]
                caps.append(
                    [year, f"{discount}센트", f"{table['delta'][0]:,}"]
                    + [
                        f"{sum(table[arm][1:]):,}"
                        for arm in ("file", "previous", "peak", "two", "steps")
                    ]
                )
                for arm in ("file", "previous"):
                    self.assertEqual(table[arm][1], 0)
                for arm in ("peak", "two", "steps"):
                    self.assertEqual(table[arm][2], 0)
        self.assertEqual(rows[12:16], future)
        self.assertEqual(rows[17:23], scores)
        self.assertEqual(rows[24:], caps)

    def test_closure_clears_previous_value_until_new_quote(self):
        for event in ("fermeture", "rupture"):
            data = f.trace(
                place(
                    ("prix", 1, "1.900"),
                    (event, 2, 3),
                    ("prix", 2, "1.700"),
                    ("prix", 4, "1.600"),
                    ("prix", 5, "1.500"),
                ),
                Counter(),
            )
            self.assertEqual(
                data,
                (
                    [stamp(1), stamp(4), stamp(5)],
                    [stamp(1), stamp(2), stamp(4), stamp(5)],
                    [1900, 0, 1600, 1500],
                ),
            )
            counts = Counter()
            self.assertEqual(list(f.windows(data, "2025", counts)), [])
            self.assertEqual(counts, {"considered": 1, "missing": 1})

    def test_ambiguous_year_is_excluded(self):
        site = place(
            ("prix", 1, "1.707"),
            ("prix", 1, "1.706"),
            ("prix", 2, "1.700"),
            ("rupture", 3, 3),
        )
        counts = Counter()
        self.assertEqual(f.trace(site, counts), ([], [], []))
        self.assertEqual(
            counts, {"ambiguous": 1, "bad_stops": 1, "conflicting_rows": 1}
        )

    def test_endpoints_restoration_and_outage_priority(self):
        start = stamp(7)
        times = [start + i for i in [-f.SPAN, 0, 900, 901, 3600, 3601]]
        for prices, expected in [
            ([110, 100, 110, 100, 0, 100], ("steady", "changed", "blocked")),
            ([110, 100, 0, 100, 110, 100], ("steady", "blocked", "blocked")),
            ([110, 100, 110, 100, 99, 100], ("steady", "changed", "changed")),
        ]:
            rows, state = next(f.windows((times, times, prices), "2025", Counter()))
            self.assertEqual(rows, ((-f.SPAN, 110), (0, 100)))
            self.assertEqual(state, expected)

    def test_resaves_support_freshness_without_restarting_change(self):
        t = stamp(9)
        first = t - f.SPAN - f.station.WEEK
        data = ([first, t], [first, t], [100, 90])
        self.assertEqual(len(list(f.windows(data, "2025", Counter()))), 1)
        stale = ([first - 1, t], [first - 1, t], [100, 90])
        self.assertEqual(list(f.windows(stale, "2025", Counter())), [])
        copied = ([first - 1, t - 4 * 3600, t], [first - 1, t], [100, 90])
        self.assertEqual(
            list(f.windows(copied, "2025", Counter())),
            list(f.windows(data, "2025", Counter())),
        )

    def test_local_clock_and_strict_expiry(self):
        for year in f.ARCHIVES:
            begin, end, changes = f.calendar(year)
            self.assertFalse(f.safe_clock(begin + 10799, year))
            self.assertTrue(f.safe_clock(begin + 10800, year))
            self.assertFalse(f.safe_clock(end - 3600, year))
            for at in changes:
                self.assertTrue(f.safe_clock(at - 3601, year))
                self.assertFalse(f.safe_clock(at - 3600, year))
                self.assertFalse(f.safe_clock(at + 86400 + 10799, year))
                self.assertTrue(f.safe_clock(at + 86400 + 10800, year))
        for lag in f.DELAYS:
            self.assertFalse(f.active(lag - f.SPAN, lag))
            self.assertTrue(f.active(lag - f.SPAN + 1, lag))

    def test_intermediate_peak_needed(self):
        # The 110 cap entered 30 min ago. 120 exited 150 min ago.
        rows = ((-10800, 120), (-9000, 115), (-1800, 105), (0, 99))
        data = f.readings.send(rows, -f.SPAN, 0)["steps"]
        self.assertEqual(f.readings.receive("steps", data, 110), -1800)
        self.assertEqual(f.readings.receive("steps", f.two_pairs(data), 110), -9000)
        levels, stats = f.evaluate(rows)
        self.assertEqual(levels, 3)
        self.assertEqual(stats[-1][2][f.ARMS.index("two")], [1, 0, 1, 0, 1])
        self.assertEqual(stats[-1][2][f.ARMS.index("peak")], [2, 0, 1, 0, 1])
        self.assertEqual(stats[-1][2][f.ARMS.index("steps")], [0] * 5)

    def test_all_caps_and_price_reversals(self):
        count = 0
        for values in product((15, 17, 20, 28), repeat=5):
            if values[-1] >= values[-2] or any(a == b for a, b in pairwise(values)):
                continue
            rows = tuple(zip((-10800, -10600, -7200, -800, 0), values, strict=True))
            limits = f.limits(rows)
            _, stats = f.evaluate(rows)
            packets = f.readings.send(rows, -10800, 0)
            for cap in range(1, 30):
                rep = max(x for x in limits if x <= cap)
                gold = None
                if values[-1] <= cap:
                    for i in range(len(rows) - 2, -1, -1):
                        if values[i] > cap:
                            gold = rows[i + 1][0]
                            break
                self.assertEqual(f.forward(rows, rep), gold)
                for arm in f.readings.ARMS:
                    self.assertEqual(
                        f.readings.receive(arm, packets[arm], cap),
                        f.readings.receive(arm, packets[arm], rep),
                    )
                for lag, stat in zip(f.DELAYS, stats, strict=True):
                    needed = gold is not None and lag - gold < 10800
                    for i, d in enumerate(f.DISCOUNTS):
                        if cap == max(1, values[0] - d):
                            self.assertEqual(
                                stat[3][i][f.ARMS.index("steps")], [int(needed), 0, 0]
                            )
                count += 1
        self.assertEqual(count, 162 * 29)

    def test_offline_report_rejects_changes(self):
        report = f.read()
        data = report["years"]["2025"]["all"]
        data["delay"]["3600"]["scores"]["steps"][0] += 1
        with self.assertRaises(ValueError):
            f.validate(report)
        with patch.object(f, "PIN", "0" * 64), self.assertRaises(ValueError):
            f.read()
