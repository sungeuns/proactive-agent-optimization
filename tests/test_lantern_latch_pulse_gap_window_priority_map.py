"""Check the offline merchant map by replaying each entry's possible first polls."""

import json
import random
import subprocess
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "tools/lantern_latch_pulse_gap_window_priority.cjs"
)
CAT = b"item,low_krw,high_krw\n"
CHANGES = b"item,rev,at_ms,total_krw,in_stock\n"
HOUR, WEEK, MARGIN = 3600000, 604800000, 4630
TOP = 999999999999
FIELDS = ("entries", "current", "history", "extra", "same")


def first_polls(path, cap):
    """Integrate first polls after each crossing, without using a sliding peak."""
    entries = current = history = same = 0
    segments = [
        (t, end, price) for (t, price), (end, _) in pairwise([*path, (WEEK, None)])
    ]
    for i, (start, _, price) in enumerate(segments):
        if not i or not price <= cap < segments[i - 1][2]:
            continue
        entries += 1
        # Each phase offers exactly one first poll in [start, start + HOUR).
        # A later crossing after a return above cap is a separate opportunity.
        for left, end, total in segments[i:]:
            if left >= start + HOUR or total > cap:
                break
            right = min(start + HOUR, end - MARGIN)
            if left >= right:
                continue
            history += right - left
            # Intersect those polls with each possible previous observation.
            # Before hour one, all phases know only the opening balance.
            for a, b, previous in segments[:i]:
                lo = max(left, a + HOUR if a else 0)
                hi = min(right, b + HOUR)
                weight = max(0, hi - lo)
                if previous > cap:
                    current += weight
                elif previous == total:
                    same += weight
    return entries, current, history, history - current, same


def csv_files(cases):
    catalog = bytearray(CAT)
    updates = []
    for sku, (low, high, path) in cases.items():
        catalog.extend(f"{sku},{low},{high}\n".encode())
        for rev, (stamp, total) in enumerate(path, 1):
            updates.append((stamp, f"{sku},{rev},{stamp},{total},1\n".encode()))
    return bytes(catalog), CHANGES + b"".join(line for _, line in sorted(updates))


def run(catalog, edits, *, valid=True):
    with tempfile.TemporaryDirectory() as folder:
        first, second = (Path(folder) / f"{key}.csv" for key in ("catalog", "applied"))
        first.write_bytes(catalog)
        second.write_bytes(edits)
        proc = subprocess.run(
            ["node", SCRIPT, first, second],
            capture_output=True,
            timeout=30,
            check=False,
        )
    if valid:
        proc.check_returncode()
        return json.loads(proc.stdout)
    if not proc.returncode or b"PRIVATE_SKU" in (proc.stdout + proc.stderr):
        raise AssertionError("Expected a rejected call without echoed merchant records")
    return None


class MerchantMap(unittest.TestCase):
    def compare(self, cases):
        rows = run(*csv_files(cases))
        self.assertEqual([row["sku"] for row in rows], list(cases))
        for row in rows:
            low, high, ledger = cases[row["sku"]]
            path = [(t, value) for t, value in ledger if t < WEEK]
            self.assertEqual((row["low"], row["high"]), (low, high))
            self.assertEqual(row["edits"], len(path) - 1)
            self.assertEqual(
                row["drops"], sum(a > b for (_, a), (_, b) in pairwise(path))
            )
            # Eligibility is constant between observed prices, even for 12-digit caps.
            probes = {low, high}
            for _, price in path:
                probes.update(x for x in (price - 1, price) if low <= x <= high)
            cursor = low
            previous = None
            for band in row["bands"]:
                self.assertEqual(band["low"], cursor)
                self.assertLessEqual(cursor, band["high"])
                self.assertLessEqual(band["high"], high)
                cursor = band["high"] + 1
                values = tuple(band[k] for k in FIELDS)
                self.assertTrue(all(type(n) is int and n >= 0 for n in values))
                self.assertNotEqual(values, previous)
                previous = values
                self.assertEqual(band["current"] + band["extra"], band["history"])
                self.assertLessEqual(band["history"], band["entries"] * HOUR)
                self.assertLessEqual(band["same"], band["extra"])
                for cap in probes | {band["low"], band["high"]}:
                    if band["low"] <= cap <= band["high"]:
                        self.assertEqual(
                            values, first_polls(path, cap), (row["sku"], cap)
                        )
            self.assertEqual(cursor, high + 1)
        return rows

    def test_exact_millisecond_cutoffs(self):
        cases = {}
        for n, extra in enumerate((-1, 0, 1)):
            cases[f"LATE{n}"] = (100, 100, [(0, 110), (WEEK - MARGIN - extra, 100)])
            cases[f"BRIEF{n}"] = (
                100,
                100,
                [(0, 110), (1, 100), (1 + MARGIN + extra, 110)],
            )
            cases[f"REPEAT{n}"] = (
                100,
                100,
                [(0, 100), (10, 110), (10 + HOUR + extra, 100)],
            )
        cases["END"] = (100, 100, [(0, 110), (WEEK, 95)])
        rows = {r["sku"]: r["bands"][0] for r in self.compare(cases)}
        for sku in ("LATE", "BRIEF"):
            self.assertEqual(
                [rows[f"{sku}{i}"]["history"] for i in range(3)], [0, 0, 1]
            )
        self.assertEqual([rows[f"REPEAT{i}"]["extra"] for i in range(3)], [1, 0, 0])
        self.assertEqual(rows["END"]["entries"], 0)

    def test_wide_domain_and_prices_on_both_sides_of_limits(self):
        self.compare(
            {
                "Z": (1, TOP, [(0, 1), (HOUR, TOP), (HOUR + 1, 1), (HOUR + 6000, 2)]),
                "A": (30, 40, [(0, 100), (1, 2), (200, 3), (HOUR, 4), (HOUR + 1, 5)]),
                "SKU_99": (TOP, TOP, [(0, TOP)]),
                "X": (5, 15, [(0, 10), (100, 14), (200, 8), (400, 12), (8000, 10)]),
            }
        )

    def test_seeded_crossings_across_one_hundred_items(self):
        rng = random.Random(205)
        cases = {}
        for i in range(100):
            clock = rng.choice([0, 3 * HOUR, 160 * HOUR])
            path = [(0, rng.randint(1, 18))]
            for _ in range(rng.randint(3, 32)):
                clock += rng.choice(
                    [1, 4629, 4630, 4631, HOUR, rng.randint(1, 2 * HOUR)]
                )
                if clock >= WEEK:
                    break
                amount = rng.randint(1, 18)
                if amount != path[-1][1]:
                    path.append((clock, amount))
            cases[f"SKU_{i}"] = (rng.randint(2, 6), rng.randint(12, 17), path)
        self.compare(cases)

    def test_maximum_rows_and_overflow(self):
        catalog = CAT + b"A,100,100\n"
        ledger = CHANGES + b"".join(
            f"A,{i + 1},{i},{101 - i % 2},1\n".encode() for i in range(150000)
        )
        result = run(catalog, ledger)[0]
        self.assertEqual(result["edits"], 149999)
        (band,) = result["bands"]
        # Only the last of 75,000 entries lasts more than 4,630ms. Its first
        # poll can see one of 74,999 earlier low instants one hour ago.
        self.assertEqual(
            tuple(band[k] for k in FIELDS),
            (75000, HOUR - 74999, HOUR, 74999, 74999),
        )
        run(catalog, ledger + b"A,150001,150000,101,1\n", valid=False)

    def test_size_limit_with_valid_data_rows(self):
        # All rows are valid, including in the oversized file. Change one
        # more LF into CRLF to test the limit before newline normalization.
        name = "A" * 32
        catalog = CAT + f"{name},1,10\n".encode()
        ledger = CHANGES + b"".join(
            f"{name},{i + 1},{100000000 + i if i else 0},{TOP - i % 2},1\n".encode()
            for i in range(130000)
        )
        gap = 8 * 1024 * 1024 - len(ledger)
        self.assertTrue(0 < gap < 130000)
        exact = ledger.replace(b"\n", b"\r\n", gap)
        self.assertEqual(run(catalog, exact)[0]["edits"], 129999)
        run(catalog, ledger.replace(b"\n", b"\r\n", gap + 1), valid=False)
        too_many = {f"X{i}": (1, 2, [(0, 3)]) for i in range(101)}
        run(*csv_files(too_many), valid=False)

    def test_csv_compatibility_and_invalid_inputs(self):
        catalog = CAT + b"PRIVATE_SKU,10,20\n"
        opening = CHANGES + b"PRIVATE_SKU,1,0,100,1\n"
        applied = opening + b"PRIVATE_SKU,2,1000,15,1\n"

        def windows(raw):
            return b"\xef\xbb\xbf" + raw.rstrip(b"\n").replace(b"\n", b"\r\n")

        self.assertEqual(run(catalog, applied), run(windows(catalog), windows(applied)))
        bad_catalogs = [
            CAT,
            catalog + b"PRIVATE_SKU,5,6\n",
            catalog + b"X,1,2\n",
            catalog.replace(b"10,20", b"20,10"),
            catalog.replace(b"10,20", b"10,1000000000000"),
            catalog.replace(b"10,", b"010,"),
            catalog + b"\n",
            b"\xef\xbb\xbf" + windows(catalog),
        ]
        for i, bad in enumerate(bad_catalogs):
            with self.subTest(catalog=i):
                run(bad, applied, valid=False)
        for i, tail in enumerate(
            (
                b"2,604800001,90,1",
                b"2,0,90,1",
                b"3,1,90,1",
                b"2,1,100,1",
                b"2,1,0,1",
                b"2,1,9,0",
                b"2,2,9,1,0",
                b"2,1,9,1\r",
                b"2,1,\xff,1",
                b"2,01,9,1",
                b"2,1,9.0,1",
                b"2,1,1e2,1",
            )
        ):
            with self.subTest(edit=i):
                run(catalog, opening + b"PRIVATE_SKU," + tail, valid=False)
        run(catalog, applied.replace(b",1,0,", b",1,1,"), valid=False)
        run(catalog, applied + b"UNKNOWN,1,0,11,1", valid=False)
