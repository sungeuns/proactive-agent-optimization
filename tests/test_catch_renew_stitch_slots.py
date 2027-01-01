"""Dated price recordings must match the day, clock and independent origin."""

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from itertools import permutations, product
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_arrival as a
from tools import offerwatch_renew_stitch_slots as slots

HEADER = b"shop,sku,zone,observed_utc,total_krw\n"
KEY = ["Demo", "RP-01", "63122"]
SCOPE = ",".join(KEY)
SOURCES = ["North", "West", "East"]
CLOCK = "09:00:00"
TODAY = date(2024, 3, 2)
EPOCH = date(1970, 1, 1)
WEEK = [105000, 105000, 104999, 104999, 105000, 105000, 105000]
EMPTY = [None] * 7


def sale(today=TODAY, format_name="json", ms=0):
    now = (today - EPOCH).days * a.DAY + ms
    row = a.public(KEY, [*WEEK, 100000], 9, now, now + 30000)
    return a.encode(row, format_name)


def quote(offset, total, today=TODAY, clock=CLOCK, scope=SCOPE):
    day = today + timedelta(days=offset)
    return f"{scope},{day}T{clock}Z,{total}\n".encode()


def csv(prices=WEEK, **params):
    return HEADER + b"".join(
        quote(i, value, **params)
        for i, value in enumerate(prices, -7)
        if value is not None
    )


def expected(values, today=TODAY):
    return a.history(KEY, list(values), (today - EPOCH).days, compact=True)


def decide(raw):
    return a.compare(a.decode(sale()), a.archive(raw), KEY, 100000, 5000, consent=True)


class SlotTests(unittest.TestCase):
    def test_review_and_reasons(self):
        first = HEADER + quote(-6, 100000) + quote(-5, 100000) + quote(-4, 100000)
        second = HEADER + quote(-6, 100000) + quote(-5, 99500)
        third = (
            HEADER
            + quote(-4, 100000)
            + quote(-5, 99500)
            + quote(-3, 104999, clock="09:00:01")
            + quote(-2, 105000, scope="Other,RP-01,63122")
            + quote(0, 105000)
        )
        ids = ["North", "NORTH", "South"]
        record, review = slots.extract(sale(), [first, second, third], ids, CLOCK)
        self.assertEqual(
            review,
            {
                "otherScope": 1,
                "outsideWeek": 1,
                "differentTime": 1,
                "matchedRows": 7,
                "upstreams": 2,
                "days": [
                    "empty",
                    "single",
                    "conflict",
                    "agreed",
                    "empty",
                    "empty",
                    "empty",
                ],
            },
        )
        self.assertEqual(record, expected([None] * 3 + [100000] + [None] * 3))
        for code in ids:
            self.assertNotIn(code, json.dumps(review))

    def test_invalid_inputs(self):
        for origins in (
            None,
            "ABC",
            [True, "B", "C"],
            SOURCES + ["Extra"],
            tuple(SOURCES),
        ):
            with self.assertRaises(ValueError):
                slots.summary(sale(), [csv()] * 3, origins, CLOCK)
        for sources in (
            None,
            (csv(),) * 3,
            [csv(), csv(), None],
            [csv(), csv(), bytearray(csv())],
        ):
            with self.assertRaises(ValueError):
                slots.summary(sale(), sources, SOURCES, CLOCK)

    def test_recover_from_complementary_gaps(self):
        pieces = [
            csv([None if n % 3 == i else price for n, price in enumerate(WEEK)])
            for i in range(3)
        ]
        for fmt, sources in product(("html", "json"), permutations(pieces)):
            result = slots.summary(sale(format_name=fmt), list(sources), SOURCES, CLOCK)
            self.assertEqual(result, expected(WEEK))
            self.assertEqual(decide(result), "candidate")

    def test_each_slot_needs_distinct_origins_and_unanimity(self):
        patterns = (
            ["Alpha", "Beta", "Gamma"],
            ["Alpha", "alpha", "Beta"],
            ["Alpha", "Beta", "aLpHa"],
            ["Beta", "ALPHA", "alpha"],
            ["Alpha", "alpha", "ALPHA"],
        )
        for ids, col in product(
            patterns, product((None, 104999, 105000, 105001), repeat=3)
        ):
            files = [csv([v] * 7) for v in col]
            unique = {
                origin.lower()
                for origin, value in zip(ids, col, strict=True)
                if value is not None
            }
            prices = set(col) - {None}
            value = (
                next(iter(prices)) if len(prices) == 1 and len(unique) >= 2 else None
            )
            self.assertEqual(
                slots.summary(sale(), files, ids, CLOCK),
                expected([value] * 7),
                (ids, col),
            )

    def test_no_alias_approval(self):
        result = slots.summary(
            sale(), [csv(), csv(), HEADER], ["aBc", "ABC", "Other"], CLOCK
        )
        self.assertEqual(result, expected(EMPTY))
        self.assertEqual(decide(result), "hold")

    def test_same_origin_conflict_is_local(self):
        for i, verdict in ((0, "hold"), (2, "candidate"), (6, "hold")):
            bad = WEEK.copy()
            bad[i] += 1
            for order in permutations(range(3)):
                files = [csv(), csv(bad), csv()]
                ids = ["Twin", "TWIN", "Other"]
                result = slots.summary(
                    sale(), [files[j] for j in order], [ids[j] for j in order], CLOCK
                )
                missing = WEEK.copy()
                missing[i] = None
                self.assertEqual(result, expected(missing))
                self.assertEqual(decide(result), verdict)

    def test_repeated_rows(self):
        for value in (105000, 105001):
            repeated = csv() + quote(-1, value)
            expected_day = 105000 if value == 105000 else None
            result = slots.summary(sale(), [repeated, csv(), csv()], SOURCES, CLOCK)
            self.assertEqual(result, expected([*WEEK[:-1], expected_day]))
            alone = slots.summary(sale(), [repeated, HEADER, HEADER], SOURCES, CLOCK)
            self.assertEqual(alone, expected(EMPTY))

    def test_scope_and_clock(self):
        for other in (
            csv(scope="demo,RP-01,63122"),
            csv(scope="Demo,rp-01,63122"),
            csv(scope="Demo,RP-01,04524"),
            csv(clock="08:59:59"),
            csv(clock="09:00:01"),
        ):
            self.assertEqual(
                slots.summary(sale(), [csv(), other, other], SOURCES, CLOCK),
                expected(EMPTY),
            )
            noise = other.replace(b"105000", b"1")
            self.assertEqual(
                slots.summary(sale(), [csv(), csv(), noise], SOURCES, CLOCK),
                expected(WEEK),
            )

    def test_clock_and_mixed_data(self):
        data = csv() + quote(-1, 1, clock="09:00:01") + quote(-1, 2, clock="08:59:59")
        result = slots.summary(sale(), [data] * 3, SOURCES, CLOCK)
        self.assertEqual(result, expected(WEEK))
        result = slots.summary(sale(), [data] * 3, SOURCES, "08:59:59")
        self.assertEqual(result, expected([None] * 6 + [2]))

    def test_no_forward_or_backward_fill(self):
        for today in (TODAY, date(2026, 1, 1), date(2024, 2, 29)):
            for ms in (0, a.DAY - 1):
                data = csv(today=today)
                noise = HEADER + b"".join(
                    quote(i, 123, today=today) for i in (-8, 0, 1)
                )
                result = slots.summary(
                    sale(today, ms=ms), [data, data, noise], SOURCES, CLOCK
                )
                self.assertEqual(result, expected(WEEK, today))
                result = slots.summary(sale(today, ms=ms), [noise] * 3, SOURCES, CLOCK)
                self.assertEqual(result, expected(EMPTY, today))

    def test_order_and_encoding(self):
        body = b"\r\n".join([HEADER.strip(), *reversed(csv().splitlines()[1:])])
        data = b"\xef\xbb\xbf" + body
        self.assertEqual(
            slots.summary(sale(), [data, csv(), HEADER], SOURCES, CLOCK), expected(WEEK)
        )

    def test_observation_fixture(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "examples/renew-stitch/observations.csv"
        )
        today = date(2026, 12, 13)
        prices = [90000, 100000, 95001, 100000, 95000, None, 90000]
        self.assertEqual(
            slots.summary(sale(today), [path.read_bytes()] * 3, SOURCES, CLOCK),
            expected(prices, today),
        )

    def test_bad_file(self):
        for raw in (
            b"",
            b"pending",
            HEADER + b"\n",
            csv().replace(b"shop,", b"store,"),
            csv().replace(b"105000", b"1.0"),
            csv().replace(b"63122", b"1234"),
            csv().replace(b"02-29", b"02-30"),
            csv(clock="24:00:00"),
            csv().replace(b"Z,", b"+09:00,"),
            b"\xff",
        ):
            with self.subTest(raw=raw[:15]), self.assertRaises(ValueError):
                slots.summary(sale(), [csv(), csv(), raw], SOURCES, CLOCK)

    def test_bad_cardinality(self):
        for count in (0, 1, 2, 4):
            with self.assertRaises(ValueError):
                slots.summary(sale(), [csv()] * count, SOURCES, CLOCK)
            with self.assertRaises(ValueError):
                slots.summary(sale(), [csv()] * 3, ["A"] * count, CLOCK)

    def test_bad_origin(self):
        for value in ("", " ", "A B", "한글", "=copy", "a,b", "alpha\n"):
            with self.subTest(origin=value), self.assertRaises(ValueError):
                slots.summary(sale(), [csv()] * 3, ["A", "B", value], CLOCK)

    def test_bad_clock(self):
        for tick in (
            "",
            "9:00:00",
            "09:00",
            "24:00:00",
            "09:00:60",
            "09:60:00",
            "09:00:00Z",
            "09:00:00.000",
            "０９:00:00",
        ):
            with self.subTest(tick=tick), self.assertRaises(ValueError):
                slots.summary(sale(), [csv()] * 3, SOURCES, tick)

    def test_bad_sale(self):
        for data in (b"", b"{}", sale() + b"\n", sale().replace(b"63122", b"56")):
            with self.assertRaises(ValueError):
                slots.summary(data, [csv()] * 3, SOURCES, CLOCK)


class FileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.offer = self.folder / "offer"
        self.offer.write_bytes(sale())
        self.paths = [self.folder / f"{origin}.csv" for origin in SOURCES]
        for path in self.paths:
            path.write_bytes(csv())

    def test_stable_files(self):
        result, review = slots.read_files(self.offer, self.paths, SOURCES, CLOCK)
        self.assertEqual(result, expected(WEEK))
        self.assertEqual(review["days"], ["agreed"] * 7)

    def test_repeated_path_or_alias(self):
        alias = self.folder / "alias"
        alias.symlink_to(self.paths[0])
        for other in (self.paths[0], self.offer, alias):
            with self.assertRaises(ValueError):
                slots.read_files(self.offer, self.paths[:2] + [other], SOURCES, CLOCK)

    def test_change_during_read(self):
        read = slots.merchant.read_file

        def replace(path):
            result = read(path)
            if path == self.paths[2]:
                self.paths[0].write_bytes(HEADER)
            return result

        with (
            patch.object(slots.merchant, "read_file", replace),
            self.assertRaises(ValueError),
        ):
            slots.read_files(self.offer, self.paths, SOURCES, CLOCK)

    def test_cli(self):
        def run(*flags):
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-S",
                    "-m",
                    "tools.offerwatch_renew_stitch_slots",
                    self.offer,
                    *self.paths,
                    "--origins",
                    *SOURCES,
                    "--utc",
                    CLOCK,
                    *flags,
                ],
                cwd=Path(__file__).resolve().parents[1],
                timeout=10,
                check=False,
                capture_output=True,
            )

        result = run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected(WEEK))
        review = run("--review")
        self.assertEqual(review.returncode, 0, review.stderr)
        self.assertEqual(json.loads(review.stdout)["matchedRows"], 21)
        self.paths[-1].write_bytes(HEADER + b"invalid")
        invalid = run()
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(invalid.stdout, b"")
        self.assertEqual(json.loads(invalid.stderr), {"status": "hold"})
