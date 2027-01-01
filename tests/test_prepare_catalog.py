"""Merchant declarations, calendar boundaries and real snapshot reader interop."""

import json
import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.prepare_catalog import Invalid, exclusive_end, prepare

ROOT = Path(__file__).resolve().parents[1]
OBSERVED = "2025-03-09T12:00:00Z"
ARGS = {"version": 1, "observed_at": OBSERVED, "scope": "USD-US-all-in"}
POLICY = {"through_zone": "America/New_York", "fixed_shipping": "2.99"}
RAW = b"""{"@context":"https://schema.org","@type":"Product","sku":"Q",
"offers":{"@type":"Offer","price":39.99,"priceCurrency":"USD",
"availability":"https://schema.org/InStock","priceValidUntil":"2025-03-09"}}"""


def run_cli(data, *options, source="-"):
    return subprocess.run(
        [
            sys.executable,
            "-B",
            "tools/prepare_catalog.py",
            source,
            "--version",
            "1",
            "--observed-at",
            OBSERVED,
            "--scope",
            "USD-US-all-in",
            *options,
        ],
        input=data,
        cwd=ROOT,
        capture_output=True,
        check=False,
    )


class CalendarTests(unittest.TestCase):
    def test_new_york_short_and_long_days(self):
        for eve, day, hours in (
            ("2025-03-08", "2025-03-09", 23),
            ("2025-11-01", "2025-11-02", 25),
        ):
            start, end = [
                datetime.fromisoformat(exclusive_end(text, "America/New_York"))
                for text in (eve, day)
            ]
            self.assertEqual((end - start).total_seconds(), hours * 3600)
            self.assertEqual(end.hour, 0)

    def test_leap_day_rollover_and_non_hour_offset(self):
        self.assertEqual(
            exclusive_end("2024-02-29", "Asia/Kathmandu"), "2024-03-01T00:00:00+05:45"
        )
        self.assertEqual(
            exclusive_end("2025-12-31", "Pacific/Kiritimati"),
            "2026-01-01T00:00:00+14:00",
        )

    def test_nonexistent_and_ambiguous_midnights_and_invalid_input(self):
        for day, zone in (
            ("2018-11-03", "America/Sao_Paulo"),
            ("2011-12-29", "Pacific/Apia"),
            ("2020-10-31", "America/Havana"),
            ("2025-01-01", "Bad/Zone"),
            ("2025-01-01", "localtime"),
            ("2025-02-29", "UTC"),
            ("20250101", "UTC"),
            ("2025-1-01", "UTC"),
            ("2025-01-01Z", "UTC"),
            ("9999-12-31", "UTC"),
        ):
            with self.subTest(day=day, zone=zone), self.assertRaises(Invalid):
                exclusive_end(day, zone)


class CatalogTests(unittest.TestCase):
    def test_exact_minor_units_at_safe_integer_boundary(self):
        # Binary floating point would lose the last cent before the reader runs.
        data = RAW.replace(b"39.99", b"90071992547409.91")
        options = {**ARGS, "through_zone": "UTC"}
        item = json.loads(prepare(data, **options, fixed_shipping="0"))["blocks"][0]
        self.assertEqual(item["offers"]["price"], "90071992547409.91")
        with self.assertRaises(Invalid):
            prepare(data, **options, fixed_shipping="0.01")

    def test_price_instant_is_distinct_from_calendar_day_policy(self):
        timestamp = b"2025-03-10T00:15:37+05:45"
        timed = RAW.replace(b"2025-03-09", timestamp)
        with self.assertRaises(Invalid):
            prepare(timed, **ARGS, **POLICY)
        with self.assertRaises(Invalid):
            prepare(RAW, **ARGS, fixed_shipping="0", price_instant=True)
        result = run_cli(timed, "--price-instant", "--fixed-shipping", "2.99")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout)["blocks"][0]["offers"]["validThrough"],
            timestamp.decode(),
        )
        mixed = b"[" + RAW + b"," + timed.replace(b'"Q"', b'"S"') + b"]"
        doc = json.loads(prepare(mixed, **ARGS, **POLICY, price_instant=True))
        self.assertEqual(
            [entry["offers"]["validThrough"] for entry in doc["blocks"]],
            ["2025-03-10T00:00:00-04:00", timestamp.decode()],
        )

    def test_price_instant_rejects_ambiguous_or_invalid_time(self):
        for expiry in (
            b"2025-03-10T12:00",
            b"2025-03-10T12:00-00:00",
            b"2025-03-10T12:00+14:01",
            b"2025-02-29T12:00Z",
            b'2025-03-10T12:00Z","validThrough":"2025-03-10T12:00Z',
        ):
            with self.subTest(expiry=expiry), self.assertRaises(Invalid):
                prepare(
                    RAW.replace(b"2025-03-09", expiry),
                    **ARGS,
                    **POLICY,
                    price_instant=True,
                )

    def test_cli_pipe_and_path_match_live_javascript_reader(self):
        options = ["--through-zone", "America/New_York", "--fixed-shipping", "2.99"]
        result = run_cli(RAW, *options)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        doc = json.loads(result.stdout)
        self.assertEqual(set(doc), {"version", "observedAt", "scope", "blocks"})
        offer = doc["blocks"][0]["offers"]
        self.assertNotIn("priceValidUntil", offer)
        self.assertEqual(offer["validThrough"], "2025-03-10T00:00:00-04:00")
        self.assertEqual(offer["price"], "39.99")
        with TemporaryDirectory() as temp:
            source = Path(temp) / "private.json"
            source.write_bytes(RAW)
            self.assertEqual(
                run_cli(None, *options, source=str(source)).stdout, result.stdout
            )
            source.write_bytes(result.stdout)
            lookup = subprocess.run(
                [
                    "node",
                    "-e",
                    """
const { openCatalog } = require("./tools/snapshot.cjs");
const t = Date.parse("2025-03-09T12:00:00Z")/1000;
let now = t;
const read = openCatalog(process.argv[1], () => now);
const atOpen = read("Q","USD");
now += 60;
console.log(JSON.stringify([atOpen.total,atOpen.valid_until-t,read("Q","USD").status]));
""",
                    str(source),
                ],
                cwd=ROOT,
                capture_output=True,
                check=True,
            )
        self.assertEqual(json.loads(lookup.stdout), [4298, 60, "stale"])

    def test_declared_policy_must_not_overwrite_published_terms(self):
        item = json.loads(prepare(RAW, **ARGS, **POLICY))["blocks"][0]
        original = json.dumps(item).replace('"value": "2.99"', '"value": 2.99').encode()
        for options in ({}, POLICY):
            result = json.loads(prepare(original, **ARGS, **options))
            self.assertEqual(result["blocks"], [item])
        with self.assertRaises(Invalid):
            prepare(original, **ARGS, fixed_shipping="3.00")
        for bad in (None, {}, [], [{}, {}]):
            item["offers"]["shippingDetails"] = bad
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                prepare(json.dumps(item).encode(), **ARGS, **POLICY)

    def test_group_and_flat_product_krw(self):
        product = json.loads(RAW.replace(b"39.99", b"680000").replace(b"USD", b"KRW"))
        variant = {**product, "sku": "S"}
        del variant["@context"]
        group = {
            "@context": "https://schema.org",
            "@type": "ProductGroup",
            "hasVariant": [variant],
        }
        doc = json.loads(
            prepare(
                json.dumps([product, group]).encode(),
                **(ARGS | {"scope": "KRW-KR-all-in"}),
                through_zone="Asia/Seoul",
                fixed_shipping="0",
            )
        )
        offer = doc["blocks"][1]["hasVariant"][0]["offers"]
        self.assertEqual(offer["validThrough"], "2025-03-10T00:00:00+09:00")
        self.assertEqual(offer["shippingDetails"]["shippingRate"]["value"], "0")

    def test_decline_incomplete_or_ambiguous_catalog(self):
        for options in (
            {},
            {"through_zone": "UTC"},
            {"fixed_shipping": "0"},
            POLICY | {"fixed_shipping": "0.001"},
        ):
            with self.subTest(options=options), self.assertRaises(Invalid):
                prepare(RAW, **ARGS, **options)
        for data in (
            RAW.replace(b'"price":', b'"pric\\u0065":"10","price":'),
            RAW.replace(b'"price":', b'"validThrough":"2026-01-01T00:00Z","price":'),
            RAW.replace(b"39.99", b"39.99000000000000000001"),
            RAW.replace(b"39.99", b"1e2"),
            RAW.replace(b"39.99", b"90071992547409.92"),
            RAW.replace(b"39.99", b"NaN"),
            RAW.replace(b"USD", b"KRW"),
            RAW.replace(b"2025-03-09", b"2025-03-09T00:00Z"),
            RAW.replace(b'"@type":"Offer"', b'"@type":"AggregateOffer"'),
            b"[" + RAW + b"," + RAW + b"]",
            b"[]",
        ):
            with self.subTest(data=data), self.assertRaises(Invalid):
                prepare(data, **ARGS, **POLICY)

    def test_cli_errors_do_not_quote_private_input(self):
        for result in (
            run_cli(b"", source="PRIVATE-PATH"),
            run_cli(b"PRIVATE-PATH\xff"),
            run_cli(RAW, "--through-zone", "PRIVATE-PATH"),
            run_cli(RAW, "--version", "2"),
            run_cli(
                RAW,
                "--fixed-shipping",
                "0",
                "--fixed-shipping",
                "1",
                "--through-zone",
                "UTC",
            ),
        ):
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"PRIVATE-PATH", result.stderr)
            self.assertNotIn(b"Traceback", result.stderr)
