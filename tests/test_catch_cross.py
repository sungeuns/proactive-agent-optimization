"""Boundary and independent decision tests for the Queensland price replay."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from optional import catch_cross as c


def crossing(path, ceiling):
    """Look back from a final affordable quote to the last unaffordable one."""
    if path[-1][1] > ceiling:
        return None
    above = [i for i, (_, p) in enumerate(path) if p > ceiling]
    return path[above[-1] + 1][0] if above else None


def claim(path, ceiling, now):
    stamp = crossing(path, ceiling)
    if stamp is not None and now - stamp < 180:
        return path[-1][1]
    return None


def decision(rows, wake, cap, delay):
    # Baselines expose exactly the selected terms, with no future rows.
    now = wake + delay
    initial = rows[0]
    old = [item for item in rows if item[0] <= wake]
    actual = [item for item in rows if item[0] <= now]
    votes = {}
    for prefix, seq, at in (("", old, wake), ("late_", actual, now)):
        votes[prefix + "seen"] = claim([initial, (at, seq[-1][1])], cap, now)
        votes[prefix + "clock"] = claim([initial, seq[-1]], cap, now)
        votes[prefix + "pair"] = claim([initial, *seq[-2:]], cap, now)
        votes[prefix + "high"] = claim(seq, cap, at)
        votes[prefix + "bands"] = votes[prefix + "full"] = claim(seq, cap, now)
    current = actual[-1][1]
    valid = claim(actual, cap, now)
    votes["check_price"] = current if current == votes["bands"] else None
    votes["check_high"] = valid if votes["bands"] is not None else None
    return crossing(actual, cap), valid, current, votes


class TestCross(TestCase):
    def test_calendar_and_utc(self):
        self.assertEqual(c.minute("31/01/2025 14:00"), c.GRID[0])
        self.assertEqual(c.minute("30/11/2025 08:00"), c.GRID[-1])
        self.assertEqual(len(c.GRID), 303 * 4)
        local = timezone(timedelta(hours=10))
        grid = [
            datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=m)
            for m in c.GRID
        ]
        self.assertEqual([d.astimezone(local).hour for d in grid], [0, 6, 12, 18] * 303)
        for bad in (
            "29/02/2025 15:00",
            "31/04/2025 08:55",
            "01/03/2025 24:00",
            "01-01-2025 00:00",
        ):
            with self.assertRaises(ValueError):
                c.minute(bad)

    def test_duplicates_conflicts_and_audit_limits(self):
        seq = [
            (3, 500),
            (4, 3500),
            (5, 3501),
            (6, 499),
            (1, 9999),
            (2, 1700),
            (2, 1700),
            (2, 1701),
            (7, 1700),
            (7, 1700),
        ]
        stats = Counter()
        self.assertEqual(
            c.timeline(seq, stats),
            [
                (1, None),
                (2, None),
                (3, 500),
                (4, 3500),
                (5, None),
                (6, None),
                (7, 1700),
            ],
        )
        self.assertEqual(
            stats,
            {
                "input": 10,
                "conflict": 1,
                "duplicates": 2,
                "valid": 3,
                "outside": 2,
                "unavailable": 1,
            },
        )

    def test_enrollment_and_common_future_exclusions(self):
        wake = 1440

        def read(seq):
            return c.enroll(seq, [a for a, _ in seq], wake)

        self.assertEqual(read([(1, 1500)]), "absent")
        self.assertEqual(read([(-1, 1500), (0, None), (1, 1500)]), "down")
        self.assertEqual(read([(-31 * 1440 - 1, 1600)]), "old")
        self.assertEqual(read([(-31 * 1440, 1600)]), [(0, 1600)])
        for t in (1, wake, wake + 15, wake + 60):
            self.assertEqual(read([(0, 1500), (t, None), (t + 1, 1500)]), "gap")
        self.assertEqual(
            read(
                [
                    (-6, None),
                    (-2, 1700),
                    (10, 1700),
                    (11, 1650),
                    (12, 1650),
                    (wake + 61, None),
                ]
            ),
            [(0, 1700), (11, 1650)],
        )

    def test_expiry_at_left_edge_and_unchanged_quote(self):
        for age in (179, 180, 181):
            rows = [(-1440, 1750), (-age, 1700)]
            snapshot = c.pack(rows, 0)
            self.assertEqual(snapshot["high"], (1700, 1750 if age < 180 else 1700))
            self.assertEqual(
                c.decide(snapshot, 1750, 1700, 0)["bands"], 1700 if age < 180 else None
            )
        rows = c.enroll([(-1440, 1750), (-180, 1700), (-1, 1700)], [-1440, -180, -1], 0)
        self.assertEqual(c.pack(rows, 0)["clock"], [(-180, 1700)])
        self.assertEqual(c.target(rows, 1700, 0), (-180, 1700))

    def test_independent_full_paths_all_arms(self):
        checks = 0
        times = (-1440, -181, -180, -150, -120, -1, 0, 15, 60)
        # Include later changes exactly on both decision boundaries.
        for amounts in product((1699, 1700, 1701), repeat=6):
            seq = list(zip(times, (*amounts, 1700, 1699, 1701), strict=True))
            rows = c.enroll(seq, times, 0)
            early = c.pack(rows, 0)
            for cap in (1698, 1699, 1700, 1701):
                for lag in (0, 15, 60):
                    self.assertEqual(
                        c.vote(rows, 0, cap, lag, early, c.pack(rows, lag)),
                        decision(rows, 0, cap, lag),
                    )
                    checks += 1
        self.assertEqual(checks, 8748)

    def test_conditional_recheck_cannot_recover_new_entries(self):
        for latest, truth, price_only, with_high in [
            ([(15, 1650)], 1650, None, None),
            ([(-60, 1640), (15, 1650)], 1650, None, 1650),
            ([(-60, 1640), (15, 1660), (60, 1640)], 1640, 1640, 1640),
            ([(-60, 1640), (15, 1660)], None, None, None),
            ([(-120, 1640)], None, None, None),
        ]:
            rows = [(-1440, 1670), *latest]
            at, answer, current, votes = c.vote(
                rows, 0, 1650, 60, c.pack(rows, 0), c.pack(rows, 60)
            )
            self.assertEqual(
                (answer, votes["check_price"], votes["check_high"], votes["late_high"]),
                (truth, price_only, with_high, truth),
            )
            cell = c.newcell()
            c.measure(cell, at, answer, current, votes, 0, 60)
            self.assertEqual(cell["extra"], int(votes["bands"] is not None))

    def test_accumulation_and_reporting_margin(self):
        cell = c.newcell()
        for at, truth, current, stale in [
            (-90, 100, 100, 100),
            (-89, 100, 100, 90),
            (1, 100, 100, None),
            (-120, None, 100, 100),
        ]:
            votes = dict.fromkeys(c.ARMS, stale)
            c.measure(cell, at, truth, current, votes, 0, 60)
        self.assertEqual(
            [cell[k] for k in ("eligible", "border", "after", "extra")], [3, 1, 1, 3]
        )
        self.assertEqual(cell["outcomes"]["bands"], [1, 1, 1])

    def test_all_saved_examples_have_claimed_disagreement(self):
        kinds = set()
        for panel in c.read()["fuels"].values():
            for name, case in panel["examples"].items():
                kinds.add(name)
                wake, cap, lag, rows = (
                    case[k] for k in ("wake", "cap", "delay", "rows")
                )
                expected = decision(rows, wake, cap, lag)
                self.assertEqual(
                    c.vote(
                        rows,
                        wake,
                        cap,
                        lag,
                        c.pack(rows, wake),
                        c.pack(rows, wake + lag),
                    ),
                    expected,
                )
                _, truth, current, votes = expected
                flags = {
                    "missed": lag == 0 and truth and votes["pair"] is None,
                    "stale": lag == 0 and not truth and votes["pair"],
                    "expired": lag == 60
                    and votes["high"]
                    and not truth
                    and not votes["bands"],
                    "changed": lag == 60
                    and truth
                    and votes["bands"]
                    and votes["bands"] != current,
                    "new": lag == 60 and truth and not votes["bands"],
                }
                self.assertTrue(flags[name])
        self.assertTrue({"new", "expired", "changed", "stale"} <= kinds)

    def test_input_and_code_pins(self):
        with (
            patch.object(c.qld, "FILES", c.qld.FILES[::-1]),
            self.assertRaises(ValueError),
        ):
            c.qld.sources()
        with self.assertRaises(ValueError):
            c.qld._check(1, b"unexpected")
        with patch.object(c, "PLAN_SHA", "f" * 64), self.assertRaises(ValueError):
            c.bindings()
        with patch.object(c, "PIN", "f" * 64), self.assertRaises(ValueError):
            c.read()

    def test_monthly_csv_grouping_and_exact_input_pin(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.csv"
            text = (
                "SiteId,Fuel_Type,TransactionDateutc,Price\n"
                "1,Unleaded,01/01/2025 00:00,1750\n"
                "1,Unleaded,01/01/2025 00:00,1650\n"
                "1,Diesel,01/01/2025 00:00,1800\n"
                "1,Other,01/01/2025 00:00,1900\n"
                "2,Unleaded,01/01/2025 01:30,2000\n"
            )
            path.write_text(text, encoding="utf-8-sig")
            with patch.object(c.qld, "verify", return_value=(path,)):
                raw, grouped = c.group()
                self.assertEqual(raw, 5)
                self.assertEqual(grouped["Diesel"], {1: [(0, 1800)]})
                self.assertEqual(
                    grouped["Unleaded"], {1: [(0, 1750), (0, 1650)], 2: [(90, 2000)]}
                )
                self.assertEqual(
                    c.timeline(grouped["Unleaded"][1], Counter()), [(0, None)]
                )
                path.write_text(text.replace("1750", "17.50"))
                with self.assertRaises(ValueError):
                    c.group()
            raw = path.read_bytes()
            with patch.object(c.qld, "FILES", (("sample", len(raw), c.sha(raw)),)):
                c.qld._check(1, raw)
                with self.assertRaises(ValueError):
                    c.qld._check(1, raw.replace(b"2000", b"2001"))

    def test_history_at_registration_cap_and_overlapping_levels(self):
        rows = [(-1440, 1700), (-150, 1750), (-130, 1725), (-30, 1670), (-1, 1660)]
        snapshot = c.pack(rows, 0)
        self.assertEqual(
            snapshot["bands"], (1660, [(-1, 1670), (-30, 1725), (-130, 1750)])
        )
        at, truth, _, votes = c.vote(rows, 0, 1700, 0, snapshot, snapshot)
        self.assertEqual(
            (at, truth, votes["pair"], votes["high"]), (-30, 1660, None, 1660)
        )
        self.assertEqual(c.target(rows, 1730, 0), (-130, 1660))
        later = c.pack(rows, 60)
        self.assertEqual(later["high"], (1660, 1725))
        for cap in (1660, 1669, 1670, 1700, 1724, 1725, 1730, 1750):
            self.assertEqual(
                c.vote(rows, 0, cap, 60, snapshot, later), decision(rows, 0, cap, 60)
            )

    def test_canonical_score_pin_blocks_plausible_changes(self):
        doc = c.read()
        # A single previously silent stale prediction could satisfy range checks.
        doc["fuels"]["Unleaded"]["grid"]["20"]["60"]["outcomes"]["seen"][1] += 1
        with patch.object(c, "FILE") as saved, self.assertRaises(ValueError):
            saved.read_bytes.return_value = c.encode(doc)
            c.read()

    def test_score_mutations(self):
        for name in ("eligible", "extra", "wrong", "source", "stats"):
            report = c.read()
            panel = report["fuels"]["Unleaded"]
            row = panel["grid"]["20"]["60"]
            if name in ("eligible", "extra"):
                row[name] += 1
            elif name == "wrong":
                row["outcomes"]["late_high"][2] += 1
            elif name == "source":
                report["sources"]["source"]["files"][0]["sha256"] = "f" * 64
            else:
                panel["stats"]["included"] -= 1
            with self.assertRaises(ValueError):
                c.audit(report)
