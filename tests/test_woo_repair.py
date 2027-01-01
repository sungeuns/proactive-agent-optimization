"""Check every saved import and the public offline converter, without a store."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

from optional.woo.repair import NEW, REPORT, SOURCE, ZONES, corrected, design
from tools.woo_dates import HEADER, LIMIT, Invalid, canonical, review

ROOT = Path(__file__).resolve().parents[1]
HEAD = ",".join(HEADER) + "\n"


class WooRepair(unittest.TestCase):
    def test_imports_reproduce_both_endpoints(self):
        original = json.loads(SOURCE.read_bytes())["stores"]
        fixed = json.loads(REPORT.read_bytes())
        self.assertEqual(set(fixed), set(ZONES))
        total = [0, 0, 0, 0]
        for zone in ZONES:
            control = original[zone]["cases"]
            result = fixed[zone]
            pairs = result["pairs"]
            values = design(control)
            summary, canonical_rows = corrected(zone, values)
            self.assertEqual(summary, result["conversion"])
            self.assertEqual(set(pairs), set(values) | set(canonical_rows))
            for key, row in control.items():
                self.assertEqual(row, pairs[key])
            for key, items in (values | canonical_rows).items():
                record = pairs[key]
                self.assertEqual(
                    [record[k] for k in ("from", "to", "expected_from", "expected_to")],
                    items,
                )
                match = items[2:] == [record["stored_from"], record["stored_to"]]
                self.assertEqual(record["matches"], match)
                if key.startswith("fixed_"):
                    self.assertTrue(match)
            for offset, (name, labels) in enumerate(
                (("original", control), ("new", NEW))
            ):
                before = sum(pairs[k]["matches"] for k in labels)
                after = sum(pairs["fixed_" + k]["matches"] for k in labels)
                self.assertEqual(
                    result[name],
                    {
                        "cases": len(labels),
                        "before": before,
                        "after": after,
                        "regressions": 0,
                    },
                )
                total[2 * offset] += before
                total[2 * offset + 1] += after
        self.assertEqual(total, [47, 80, 13, 30])

    def test_dst_gaps_and_overlaps_require_offsets(self):
        zone = ZoneInfo("America/New_York")
        for value in ("2030-11-03T01:15", "2030-03-10T02:15"):
            with self.assertRaisesRegex(Invalid, "ambiguous or nonexistent"):
                canonical(value, zone)
        self.assertEqual(
            canonical("2030-11-03T01:15-04:00", zone)[0], "2030-11-03T05:15:00Z"
        )
        self.assertEqual(
            canonical("2030-11-03T01:15-05:00", zone)[0], "2030-11-03T06:15:00Z"
        )
        self.assertEqual(
            canonical("2030-03-10", zone, end=True)[0], "2030-03-11T03:59:59Z"
        )

    def test_utc_calendar_bounds(self):
        for bad in (
            "2030-02-29",
            "2030-04-31",
            "2030-01-02T20:00-00:00",
            "2030-01-02T20:00+14:01",
            "2030-01-02T20:00+05:60",
            "2030-01-02T20:00:60Z",
            "2000-01-01T01:00+14:00",
            "9999-12-31T23:59-11:00",
            "0001-01-01T00:00+01:00",
            "-1",
            "203001",
            "2100-01-01",
        ):
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                canonical(bad, ZoneInfo("UTC"))
        raw = (
            "\ufeff" + HEAD + '"abc",1999-12-31T19:00-05:00,2100-01-01T08:59:59+09:00\n'
        ).encode()
        summary, out = review(raw, "Asia/Seoul")
        self.assertEqual(summary["rows"], 1)
        self.assertEqual(out, HEAD + "abc,2000-01-01T00:00:00Z,2099-12-31T23:59:59Z\n")
        self.assertEqual(review(out.encode(), "UTC")[0]["rewritten"], 0)

    def test_limits_and_invalid_rows(self):
        line = "id,2031-02-28,2031-03-01\n"
        for raw in (
            b"\xff",
            b"0" * (LIMIT + 1),
            b"",
            (HEAD + line + line.upper()).encode(),
            (HEAD + "=s,2031-01-01,2032-01-01").encode(),
            (HEAD + "s,2031-01-01,2030-01-01").encode(),
            (HEAD + "s,2031-01-01,2032-01-01,other").encode(),
            (HEAD + "no,,").encode(),
        ):
            with self.assertRaises(Invalid):
                review(raw, "UTC")
        for name in (
            "",
            "../bad",
            "/usr/bin",
            "right/UTC",
            "localtime",
            "Missing/Place",
        ):
            with self.assertRaises(Invalid):
                review((HEAD + line).encode(), name)
        rows = HEAD + "".join(str(i) + line for i in range(10000))
        self.assertEqual(review(rows.encode(), "UTC")[0]["rows"], 10000)
        with self.assertRaises(Invalid):
            review((rows + line).encode(), "UTC")

    def test_cli_diagnostics_and_no_partial_emission(self):
        def command(data, *opts):
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "tools.woo_dates",
                    "-",
                    "--zone",
                    "Asia/Seoul",
                    *opts,
                ],
                cwd=ROOT,
                input=data,
                capture_output=True,
                check=False,
            )

        example = (ROOT / "examples/woo-sale.csv").read_bytes()
        result = command(example)
        self.assertEqual(json.loads(result.stdout)["rewritten"], 2)
        self.assertNotIn(b"SEOUL", result.stdout)
        result = command(example, "--emit")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout.count(b"2030-01-02T01:00:00Z,2030-01-02T03:00:00Z"), 3
        )
        for extra in (b"PRIVATE,2030-01-02,\n", b"PRIVATE,bad,2030-01-01\n"):
            result = command(example + extra, "--emit")
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"PRIVATE", result.stderr)
        self.assertIn(
            b"blank end", command(example + b"PRIVATE,2030-01-02,\n", "--emit").stderr
        )
        self.assertEqual(command(example, "--zone", "UTC").returncode, 2)
