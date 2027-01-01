"""DailyWatch 2+1. Two A units use an explicit combined price, plus one B."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_dailywatch as plain
from tools import offerwatch_renew_dailywatch_bundle as bundle

HEADER = "day,shop,sku,price_minor,two_minor"
ZERO = date(2026, 12, 29)
MAX = 1_000_000_000


def stamp(i):
    return (ZERO + timedelta(days=i)).isoformat()


def a(i, two=14, unit=7):
    return f"{stamp(i)},shop,A,{unit},{two}"


def b(i, unit=5):
    return f"{stamp(i)},shop,B,{unit},"


def csv(*rows):
    return ("\n".join((HEADER, *rows)) + "\n").encode()


def tick(i, two=14, unit=7, other=5):
    return {
        "day": stamp(i),
        "shop": "shop",
        "skus": ["A", "B"],
        "price_minor": [unit, other],
        "two_minor": two,
    }


def profile():
    return {
        "shop": "shop",
        "skus": ["A", "B"],
        "watches": [
            {"id": "exact", "cap": 20, "fee": 3, "repeat": True},
            {"id": "free", "cap": 18, "fee": 0, "repeat": True},
            {"id": "already", "cap": 19, "fee": 0, "repeat": True},
            {"id": "too-low", "cap": 20, "fee": 4, "repeat": True},
        ],
    }


EXPECTED = [{"id": "exact", "total": 20}, {"id": "free", "total": 17}]


class BundleCSV(unittest.TestCase):
    def test_unsorted_bom_and_discounts(self):
        raw = csv(a(2, 8), b(0), b(2), a(0), b(1), a(1, 12))
        data = bundle.parse(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"))
        self.assertEqual(list(bundle.feed(data)), [tick(0), tick(1, 12), tick(2, 8)])
        self.assertEqual(
            bundle.compare(data, 20, 3, 1),
            {
                "rows": 6,
                "days": 3,
                "runs": 1,
                "affordable": 2,
                "checks": 2,
                "opportunities": 1,
                "html": 1,
                "history": 1,
                "recovered": 0,
                "missed": 0,
            },
        )

    def test_reject_malformed_csv(self):
        regular = csv(a(0), b(0))
        wrong = [
            b"",
            b"\xff",
            regular + b"\n",
            bytearray(regular),
            regular.replace(b"two_minor", b"two"),
            regular.replace(b",two_minor", b""),
            b"day,shop,sku,price_minor\n2026-12-29,shop,A,7\n2026-12-29,shop,B,5\n",
            csv(a(0)),
            csv(a(0), a(1)),
            csv(a(0), b(0), a(0, 11)),
            csv(a(0), b(0), b(0)),
            csv(a(0), b(0), b(1).replace(",B,", ",C,")),
            csv(a(0), b(0).replace("shop", "elsewhere")),
            csv(a(0), b(0) + "8"),
            csv(a(0), b(0) + " "),
            csv(a(0), b(0).rstrip(",")),
            csv(a(0) + ",", b(0)),
            csv(a(0), b(0), a(1, "")),
            csv(a(0), b(0), b(1) + "9"),
            csv(a(0), b(0, 0)),
            csv(a(0, unit="7\r"), b(0)),
            csv(a(0), b(0, "5\r"), a(1)),
            csv(a(0, MAX + 2, MAX + 1), b(0)),
            csv(a(0), b(0, MAX + 1)),
            csv(a(0), b(0).replace(stamp(0), "2026-02-29")),
        ]
        for two in (
            "",
            0,
            6,
            7,
            15,
            2 * MAX + 1,
            "08",
            "+9",
            " 8",
            "8.0",
            "8e0",
            "８",
            "-1",
            "8 ",
            "null",
        ):
            wrong.append(csv(a(0, two), b(0)))
        for i, raw in enumerate(wrong):
            with self.subTest(i=i), self.assertRaises(ValueError):
                bundle.parse(raw)

    def test_limits(self):
        raw = csv(a(0, 2 * MAX, MAX), b(0, MAX), a(1, MAX + 1, MAX), b(1, MAX))
        data = bundle.parse(raw.rstrip())
        self.assertEqual(bundle.compare(data, 4 * MAX, MAX, 1)["affordable"], 2)
        self.assertEqual(bundle.compare(data, 4 * MAX - 1, MAX, 1)["history"], 1)
        self.assertEqual(bundle.compare(data, 3 * MAX, MAX, 1)["affordable"], 0)
        for params in (
            (True, 0, 1),
            (10, False, 1),
            (1, 0, True),
            (0, 0, 1),
            (MAX * 4 + 1, 0, 1),
            (10, MAX + 1, 1),
            (10, 0, 4),
        ):
            with self.subTest(params=params), self.assertRaises(ValueError):
                bundle.compare(data, *params)
        for amount in (MAX, 2 * MAX + 1):
            with self.assertRaises(ValueError):
                bundle.parse(csv(a(0, amount, MAX), b(0)))

    def test_incomplete_rows_break_runs(self):
        data = bundle.parse(
            csv(
                a(0),
                b(0),
                a(1, 10),
                b(2),
                a(2, 12),
                b(3),
                a(4, 12),
                b(4),
                a(6),
                b(6),
                a(7, 12),
                b(7),
            )
        )
        self.assertEqual(
            list(bundle.feed(data)),
            [tick(0), tick(2, 12), tick(4, 12), tick(6), tick(7, 12)],
        )
        self.assertEqual(
            bundle.compare(data, 20, 3, 1),
            {
                "rows": 12,
                "days": 5,
                "runs": 4,
                "affordable": 3,
                "checks": 1,
                "opportunities": 1,
                "html": 1,
                "history": 1,
                "recovered": 0,
                "missed": 0,
            },
        )
        monitor = bundle.Monitor(profile())
        results = [monitor.step(msg) for msg in bundle.feed(data)]
        self.assertEqual([r["state"] for r in results], ["baseline"] * 4 + ["checked"])
        self.assertEqual(results[-1]["candidates"], EXPECTED)

    def test_unchanged_units_but_returning_two_price(self):
        raw = csv(a(0, 12), b(0), a(1, 13), b(1), a(2, 12), b(2))
        parsed = bundle.parse(raw)
        self.assertEqual(
            bundle.compare(parsed, 20, 3, 2),
            {
                "rows": 6,
                "days": 3,
                "runs": 1,
                "affordable": 2,
                "checks": 1,
                "opportunities": 1,
                "html": 0,
                "history": 1,
                "recovered": 1,
                "missed": 0,
            },
        )


class BundleMonitor(unittest.TestCase):
    def test_fee_and_quantity_crossings(self):
        monitor = bundle.Monitor(profile())
        self.assertEqual(monitor.step(tick(0)), {"state": "baseline", "candidates": []})
        self.assertEqual(
            monitor.step(tick(1, 12)), {"state": "checked", "candidates": EXPECTED}
        )
        # A single-unit change does not change an explicit two-unit subtotal.
        self.assertEqual(monitor.step(tick(2, 12, 8))["candidates"], [])
        self.assertEqual(monitor.step(tick(3, 12, 8, 7))["candidates"], [])
        for name in ("free", "free"):
            self.assertEqual(
                monitor.step({"cancel": name}), {"state": "cancelled", "candidates": []}
            )
        self.assertEqual(monitor.step(tick(4, 12, 8))["candidates"], EXPECTED[:1])

    def test_same_day_conflicts_baseline_and_old_rows(self):
        for conflict in (tick(0, 12), tick(0, 14, 8), tick(0, 14, 7, 6)):
            monitor = bundle.Monitor(profile())
            monitor.step(tick(0))
            for msg, state in (
                (tick(0), "duplicate"),
                (conflict, "conflict"),
                (tick(0), "conflict"),
                (tick(1, 12), "baseline"),
                (tick(0), "older"),
                (tick(2), "checked"),
                (tick(4, 12), "baseline"),
            ):
                self.assertEqual(monitor.step(msg), {"state": state, "candidates": []})

    def test_required_integer_and_scope(self):
        monitor = bundle.Monitor(profile())
        monitor.step(tick(0))
        original = tick(1, 12)
        bad = [
            {k: v for k, v in original.items() if k != "two_minor"},
            original | {"shop": "elsewhere"},
            original | {"skus": ["B", "A"]},
            original | {"cancel": "free"},
            {"cancel": "missing"},
            original | {"extra": 4},
        ]
        bad.extend(
            original | {"two_minor": x}
            for x in (None, 12.0, True, "12", 7, 0, 15, MAX * 2 + 1)
        )
        bad.extend(
            original | {"price_minor": x}
            for x in ([7], [True, 5], [7, None], [7, 0], [7, 5, 8], (7, 5))
        )
        for msg in bad:
            with self.subTest(msg=msg), self.assertRaises(ValueError):
                monitor.step(msg)
        self.assertEqual(monitor.step(original)["candidates"], EXPECTED)

    def test_consent_and_unique_watch_ids(self):
        for key, value in (
            ("id", "free"),
            ("repeat", 1),
            ("repeat", False),
            ("cap", True),
            ("fee", -1),
        ):
            settings = profile()
            settings["watches"][0][key] = value
            with self.assertRaises(ValueError):
                bundle.Monitor(settings)


class BundleCLI(unittest.TestCase):
    def test_publish_watch_and_bundle(self):
        raw = csv(a(0), b(0), a(1, 12), b(1))
        events = list(bundle.main(["publish"], io.BytesIO(raw)))
        self.assertEqual(events, [tick(0), tick(1, 12)])
        (result,) = bundle.main(["bundle", "20", "3", "1"], io.BytesIO(raw))
        self.assertEqual(result["history"], 1)
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.json"
            config.write_text(json.dumps(profile()), encoding="utf-8")
            messages = b"".join(
                json.dumps(row).encode() + b"\n"
                for row in events + [{"cancel": "free"}]
            )
            actual = list(bundle.main(["watch", str(config)], io.BytesIO(messages)))
            self.assertEqual(
                actual,
                [
                    {"state": "baseline", "candidates": []},
                    {"state": "checked", "candidates": EXPECTED},
                    {"state": "cancelled", "candidates": []},
                ],
            )
        for args in (
            ["feed"],
            ["publish", "extra"],
            ["bundle", "020", "3", "1"],
            ["unknown"],
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                list(bundle.main(args, io.BytesIO(raw)))

    def test_cli_rejects_without_disclosing_input(self):
        proc = subprocess.run(
            [sys.executable, "-B", "-S", "-m", bundle.__name__, "publish"],
            cwd=Path(bundle.__file__).resolve().parents[1],
            input=b"invalid-private-data\n",
            capture_output=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(
            (proc.returncode, proc.stdout, proc.stderr), (1, b"", b"hold\n")
        )


class EquivalentAndExhaustive(unittest.TestCase):
    def test_explicit_regular_pairs_match_single_price_tool(self):
        raw = csv(
            *(
                line
                for i in range(32)
                for line in (a(i, 2 * (6 + i % 4), 6 + i % 4), b(i, 3 + i % 3))
            )
        )
        old = plain.parse(
            b"\n".join(row.rsplit(b",", 1)[0] for row in raw.splitlines())
        )
        new = bundle.parse(raw)
        for period in (1, 2, 3, 7, 14):
            self.assertEqual(
                bundle.compare(new, 20, 3, period), plain.compare(old, 20, 3, period)
            )
        old_monitor = plain.Monitor(profile())
        new_monitor = bundle.Monitor(profile())
        for prev, current in zip(plain.feed(old), bundle.feed(new), strict=True):
            legacy = old_monitor.step(prev)
            explicit = new_monitor.step(current)
            self.assertEqual(legacy["state"], explicit["state"])
            self.assertCountEqual(legacy["candidates"], explicit["candidates"])

    def test_independent_short_price_series(self):
        for offers in product((11, 12, 13), repeat=5):
            data = bundle.parse(
                csv(*(row for i, p in enumerate(offers) for row in (a(i, p), b(i))))
            )
            affordable = [p + 5 + 3 <= 20 for p in offers]
            entries = [
                i for i in range(1, 5) if affordable[i] and not affordable[i - 1]
            ]
            for period in (1, 2, 3, 7, 14):
                checks = range(period, 5, period)
                direct = sum(
                    affordable[i] and not affordable[i - period] for i in checks
                )
                historical = sum(
                    affordable[i] and any(i - period < j <= i for j in entries)
                    for i in checks
                )
                self.assertEqual(
                    bundle.compare(data, 20, 3, period),
                    {
                        "rows": 10,
                        "days": 5,
                        "runs": 1,
                        "affordable": sum(affordable),
                        "checks": len(checks),
                        "opportunities": len(entries),
                        "html": direct,
                        "history": historical,
                        "missed": len(entries) - historical,
                        "recovered": historical - direct,
                    },
                    (offers, period),
                )
