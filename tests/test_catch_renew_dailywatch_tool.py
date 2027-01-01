"""Independent tests of DailyWatch's strict local inputs, chronology and scoring."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from itertools import groupby, product
from pathlib import Path

from tools import offerwatch_renew_dailywatch as app

HEADER = "day,shop,sku,price_minor"
FIRST = "2024-02-28,shop,Q,10"
SECOND = "2024-02-28,shop,S,9"
ORIGIN = date(2024, 2, 28)
MAX = 1_000_000_000


def csv(*rows):
    return ("\n".join([HEADER, *rows]) + "\n").encode()


def watch(name="user", cap=25, fee=0):
    return {"id": name, "cap": cap, "fee": fee, "repeat": True}


def config(*users):
    return {"shop": "shop", "skus": ["Q", "S"], "watches": list(users) or [watch()]}


def tick(day, q=10, s=9):
    return {
        "day": (ORIGIN + timedelta(days=day)).isoformat(),
        "shop": "shop",
        "skus": ["Q", "S"],
        "price_minor": [q, s],
    }


def send(*rows):
    return b"".join(json.dumps(row).encode() + b"\n" for row in rows)


class PublicInput(unittest.TestCase):
    def test_unsorted_rows_first_seen_sku_and_partial_days(self):
        raw = csv(
            "2024-03-01,shop,Q,7",
            SECOND,
            "2024-02-29,shop,S,9",
            "2024-03-01,shop,S,9",
            FIRST,
        )
        parsed = app.parse(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"))
        self.assertEqual([tick(0), tick(2, 7)], list(app.feed(parsed)))
        self.assertEqual(parsed["days"][1], (ORIGIN.toordinal() + 1, None, 9))
        result = app.compare(parsed, 25, 0, 1)
        self.assertEqual((result["rows"], result["days"], result["runs"]), (5, 2, 2))
        self.assertEqual(result["checks"], 0)
        rev = app.parse(csv(SECOND, FIRST).rstrip())
        self.assertEqual(rev["skus"], ["S", "Q"])
        self.assertEqual(rev["days"], [(ORIGIN.toordinal(), 9, 10)])
        self.assertEqual(app.compare(rev, 28, 0, 1)["affordable"], 1)
        self.assertEqual(
            app.compare(app.parse(csv(FIRST, SECOND)), 28, 0, 1)["affordable"], 0
        )

    def test_bad_csv(self):
        valid = csv(FIRST, SECOND)
        failures = [
            b"",
            valid + b"\n",
            bytearray(valid),
            valid + b"\xff",
            valid.replace(b"price_minor", b"price"),
            csv(FIRST),
            csv(FIRST, FIRST),
            csv(FIRST, SECOND, FIRST),
            csv(FIRST, SECOND, FIRST.replace(",Q,", ",X,")),
            csv(FIRST, SECOND.replace("shop", "other")),
            csv(FIRST, SECOND + ",extra"),
            csv(FIRST, SECOND.replace(",S,", ",")),
            csv(FIRST, SECOND.replace(",S,", ',"S",')),
            csv(FIRST, SECOND.replace("shop", "s" * 65)),
            csv(FIRST, SECOND.replace("shop", "-s")),
            csv(FIRST, SECOND.replace(",S,", ",기타,")),
            csv(FIRST, SECOND.replace("S", "S\0")),
        ]
        failures.extend(
            csv(FIRST, f"2024-02-28,shop,S,{x}")
            for x in (
                "",
                "0",
                "-1",
                "+2",
                "09",
                " 9",
                "9 ",
                "9.0",
                "9e2",
                "９",
                str(MAX + 1),
            )
        )
        failures.extend(
            csv(FIRST, f"{d},shop,S,5")
            for d in (
                "2023-02-29",
                "2024-02-30",
                "1999-12-31",
                "2100-01-01",
                "2024-2-01",
                "20240229",
            )
        )
        for raw in failures:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                app.parse(raw)

    def test_row_and_byte_limits(self):
        rows = [
            f"{(ORIGIN + timedelta(days=n)).isoformat()},shop,{key},{MAX}"
            for n in range(5000)
            for key in ("Q", "S")
        ]
        data = csv(*rows)
        self.assertEqual(len(app.parse(data)["days"]), 5000)
        with self.assertRaises(ValueError):
            app.parse(data + b"2099-01-01,shop,S,8\n")
        too_large = data.replace(b"shop", b"a" * 64).replace(
            b",Q,", b"," + b"q" * 64 + b","
        )
        self.assertGreater(len(too_large), 1048576)
        with self.assertRaises(ValueError):
            app.parse(too_large)

    def test_numeric_limits_and_periods(self):
        parsed = app.parse(csv(f"2000-01-01,shop,Q,{MAX}", f"2000-01-01,shop,S,{MAX}"))
        self.assertEqual(app.compare(parsed, 4 * MAX, MAX, 14)["affordable"], 1)
        self.assertEqual(app.compare(parsed, 4 * MAX - 1, MAX, 14)["affordable"], 0)
        for values in (
            (True, 0, 1),
            (1, False, 1),
            (1, 0, True),
            (1, 0, 4),
            (1, 0, 0),
            (1, 0, 15),
            (0, 0, 1),
            (4 * MAX + 1, 0, 1),
            (1, MAX + 1, 1),
            (1, -1, 1),
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                app.compare(parsed, *values)


class PrivateInput(unittest.TestCase):
    def test_decode_disallows_silent_coercion(self):
        for raw in (
            b"",
            b"\xff",
            b"{",
            b'{"a":1,"a":2}',
            b'{"a":[{"x":2,"x":2}]}',
            b"NaN",
            b"Infinity",
            b"-Infinity",
            b"1.0",
            b"1e7",
            b"{}" + b" " * 65535,
        ):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                app.decode(raw)
        self.assertEqual(app.decode(b"{}" + b" " * 65534), {})

    def test_private_watch_contract(self):
        members = [watch(f"id{i}") for i in range(256)]
        self.assertEqual(len(app.book(config(*members))), 256)
        self.assertEqual(
            app.book(config(watch("z" * 64, 1, MAX))), {"z" * 64: (1 - MAX, MAX)}
        )
        bad = [
            {},
            config() | {"extra": 1},
            config() | {"shop": "../shop"},
            config() | {"skus": ["x", "x"]},
            config() | {"skus": ["x"]},
            config() | {"skus": ("Q", "S")},
            config() | {"watches": []},
            config(*members, watch()),
            config(watch(), watch()),
        ]
        bad.extend(
            config(watch() | {k: v})
            for k, v in (
                ("id", ""),
                ("id", 123),
                ("id", "/id"),
                ("cap", True),
                ("cap", 1.5),
                ("cap", 0),
                ("cap", 4 * MAX + 1),
                ("fee", -1),
                ("fee", MAX + 1),
                ("fee", False),
                ("repeat", False),
                ("repeat", 1),
                ("extra", None),
            )
        )
        bad.extend(
            config({k: v for k, v in watch().items() if k != field})
            for field in watch()
        )
        for index, profile in enumerate(bad):
            with self.subTest(index=index), self.assertRaises(ValueError):
                app.Monitor(profile)

    def test_index_matches_inclusive_lower_exclusive_upper(self):
        entries = [(4, "z"), (-2, "negative"), (4, "a"), (5, "y"), (9, "x"), (1, "b")]
        index = app.Index(iter(entries))
        self.assertEqual(index.lower(5, 4), ["a", "z"])
        for before, current in product(range(-4, 12), repeat=2):
            expected = [
                name for cap, name in sorted(entries) if current <= cap < before
            ]
            self.assertEqual(index.lower(before, current), expected)
        self.assertEqual(app.Index([]).lower(100, 1), [])

    def test_fee_adjustment_repeat_and_cancellation(self):
        monitor = app.Monitor(
            config(
                watch("early", 29),
                watch("d", 24, 1),
                watch("a", 23),
                watch("b", 32, 4),
                watch("negative", 1, 5),
            )
        )
        self.assertEqual(monitor.step(tick(0)), {"state": "baseline", "candidates": []})
        self.assertEqual(
            monitor.step(tick(1, 7))["candidates"],
            [
                {"id": "a", "total": 23},
                {"id": "d", "total": 24},
                {"id": "b", "total": 27},
            ],
        )
        self.assertEqual(monitor.step(tick(2))["candidates"], [])
        for name in ("b", "d", "d"):
            self.assertEqual(
                monitor.step({"cancel": name}), {"state": "cancelled", "candidates": []}
            )
        self.assertEqual(
            monitor.step(tick(3, 7))["candidates"], [{"id": "a", "total": 23}]
        )
        monitor.step({"cancel": "a"})
        monitor.step(tick(4))
        self.assertEqual(
            monitor.step(tick(5, 7)), {"state": "checked", "candidates": []}
        )

    def test_duplicate_conflict_and_order(self):
        monitor = app.Monitor(config())
        series = [
            (tick(0), "baseline"),
            (tick(0), "duplicate"),
            (tick(-1, 7), "older"),
            (tick(1, 7), "checked"),
            (tick(1, 7), "duplicate"),
            (tick(0, 6), "older"),
            (tick(1, 6), "conflict"),
            (tick(1, 7), "conflict"),
            (tick(2, 5), "baseline"),
            (tick(3), "checked"),
            (tick(5, 7), "baseline"),
            (tick(6), "checked"),
            (tick(7, 7), "checked"),
        ]
        for i, (msg, state) in enumerate(series):
            res = monitor.step(msg)
            self.assertEqual(res["state"], state)
            self.assertEqual(
                res["candidates"], [{"id": "user", "total": 23}] if i in (3, 12) else []
            )

    def test_bad_rows_leave_valid_monitor_state(self):
        monitor = app.Monitor(config())
        monitor.step(tick(0))
        row = tick(1, 7)
        bad = [
            None,
            [],
            {},
            row | {"cancel": "user"},
            {"cancel": "gone"},
            row | {"day": "invalid"},
            row | {"shop": "other"},
            row | {"skus": ["S", "Q"]},
            row | {"skus": ("Q", "S")},
            row | {"watch": "user"},
        ]
        bad.extend(
            row | {"price_minor": v}
            for v in ([], [1], [True, 9], [0, 9], [MAX + 1, 1], [None, 2], (1, 2))
        )
        for msg in bad:
            with self.subTest(msg=msg), self.assertRaises(ValueError):
                monitor.step(msg)
        self.assertEqual(monitor.step(row)["candidates"], [{"id": "user", "total": 23}])


def reference(rows, cap, fee, period):
    """Enumerate individual price crossings, then score non-overlapping windows."""
    report = {
        "rows": sum((q is not None) + (s is not None) for _, q, s in rows),
        "days": 0,
        "runs": 0,
        "affordable": 0,
        "checks": 0,
        "opportunities": 0,
        "html": 0,
        "history": 0,
    }
    valid = [
        (d, 2 * q + s + fee <= cap)
        for d, q, s in rows
        if q is not None and s is not None
    ]
    report["days"] = len(valid)
    report["affordable"] = sum(yes for _, yes in valid)
    for _, block in groupby(enumerate(valid), key=lambda x: x[1][0] - x[0]):
        report["runs"] += 1
        fit = [yes for _, (_, yes) in block]
        rises = [i for i in range(1, len(fit)) if fit[i] and not fit[i - 1]]
        report["opportunities"] += len(rises)
        for right in range(period, len(fit), period):
            left = right - period
            report["checks"] += 1
            report["html"] += fit[right] and not fit[left]
            report["history"] += fit[right] and any(left < i <= right for i in rises)
    report["recovered"] = report["history"] - report["html"]
    report["missed"] = report["opportunities"] - report["history"]
    return report


class DayWindows(unittest.TestCase):
    def test_feed_monitor_against_individual_budgets(self):
        watches = [watch("x", 17, 2), watch("y", 19, 1), watch("z", 19, 4)]
        for series in product(((None, 5), (3, 6), (5, 5), (7, 5)), repeat=4):
            monitor = app.Monitor(config(*watches))
            rows = [(ORIGIN.toordinal() + i, *pair) for i, pair in enumerate(series)]
            stream = app.feed({"days": rows, "shop": "shop", "skus": ["Q", "S"]})
            for i, (q, s) in enumerate(series):
                if i == 2:
                    monitor.step({"cancel": "x"})
                if q is None:
                    continue
                checked = i > 0 and series[i - 1][0] is not None
                expected = {}
                if checked:
                    old_q, old_s = series[i - 1]
                    for member in watches:
                        if i >= 2 and member["id"] == "x":
                            continue
                        total = 2 * q + s + member["fee"]
                        prior = 2 * old_q + old_s + member["fee"]
                        if total <= member["cap"] < prior:
                            expected[member["id"]] = total
                result = monitor.step(next(stream))
                self.assertEqual(result["state"], "checked" if checked else "baseline")
                self.assertEqual(len(result["candidates"]), len(expected))
                self.assertEqual(
                    {v["id"]: v["total"] for v in result["candidates"]}, expected
                )
            self.assertEqual(list(stream), [])

    def test_exhaustive_short_histories_with_gaps(self):
        # Missing day, half row, below cap, exact cap and above cap.
        symbols = (None, (9, None), (4, 5), (5, 5), (6, 5))
        for series in product(symbols, repeat=5):
            rows = [(i + 1, *pair) for i, pair in enumerate(series) if pair is not None]
            for period in (1, 2, 3, 7, 14):
                self.assertEqual(
                    app.compare({"days": rows}, 18, 3, period),
                    reference(rows, 18, 3, period),
                    (series, period),
                )

    def test_long_windows_and_multiple_interruptions(self):
        rows = [(i + 1, 10 if i % 3 == 1 else 3, 5) for i in range(31)]
        for period in (7, 14):
            actual = app.compare({"days": rows}, 18, 3, period)
            self.assertEqual(actual, reference(rows, 18, 3, period))
            self.assertGreater(actual["missed"], 0)
            self.assertGreater(actual["recovered"], 0)


class LocalCLI(unittest.TestCase):
    @staticmethod
    def launch(*args, data=b""):
        return subprocess.run(
            [sys.executable, "-I", "-B", "-S", app.__file__, *args],
            input=data,
            capture_output=True,
            timeout=10,
            check=False,
        )

    def test_compare_feed_and_follow(self):
        public = csv(FIRST, SECOND, "2024-02-29,shop,S,9", "2024-02-29,shop,Q,7")
        comparison = self.launch("compare", "25", "0", "1", data=public)
        self.assertEqual(comparison.returncode, 0)
        self.assertEqual(json.loads(comparison.stdout)["history"], 1)
        feed = self.launch("feed", data=public)
        self.assertEqual(feed.returncode, 0)
        self.assertEqual(
            [json.loads(s) for s in feed.stdout.splitlines()], [tick(0), tick(1, 7)]
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_bytes(send(config()))
            process = self.launch(
                "follow", path, data=feed.stdout + send({"cancel": "user"})
            )
            self.assertEqual((process.returncode, process.stderr), (0, b""))
            self.assertEqual(
                [json.loads(s) for s in process.stdout.splitlines()],
                [
                    {"state": "baseline", "candidates": []},
                    {"state": "checked", "candidates": [{"id": "user", "total": 23}]},
                    {"state": "cancelled", "candidates": []},
                ],
            )
            process = self.launch("follow", path, data=b'{"secret":"local"}\n')
            self.assertEqual(
                (process.returncode, process.stdout, process.stderr),
                (1, b"", b"hold\n"),
            )

    def test_cli_rejects_bad_arguments_and_oversize_lines(self):
        source = csv(FIRST, SECOND)
        for args in (
            [],
            ["bad"],
            ["feed", "extra"],
            ["compare", "01", "0", "2"],
            ["compare", "1", "0", "5"],
            ["compare", "1", "0"],
            ["follow"],
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                list(app.main(args, io.BytesIO(source)))
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "book"
            cfg.write_bytes(send(config()))
            with self.assertRaises(ValueError):
                list(
                    app.main(
                        ["follow", cfg],
                        io.BytesIO(send(tick(0)).rstrip() + b" " * 65537),
                    )
                )
            cfg.write_bytes(send(config()) + b" " * 65537)
            with self.assertRaises(ValueError):
                list(app.main(["follow", cfg], io.BytesIO(b"")))
