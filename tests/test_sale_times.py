"""Independent approval and non-disclosure checks for one merchant listing."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from tools import sale_times as api

EX = Path(__file__).resolve().parents[1] / "examples/start"
NOW = "2032-01-01T00:00:00Z"
RAW = (EX / "merchant.json").read_bytes()
BIND = (EX / "binding.json").read_bytes()
TABLE = (EX / "offers.tsv").read_bytes()
MINUTE = (EX / "minute.json").read_bytes()


def modify(raw, **updates):
    return json.dumps(json.loads(raw) | updates).encode()


class Times(unittest.TestCase):
    def test_projection_and_alternatives(self):
        selected = api.approved(RAW, "merchant", BIND, NOW)
        self.assertEqual(
            selected, {"sku": "OW-M1", "validFrom": "2032-01-02T01:02:21Z"}
        )
        self.assertEqual(
            api.approved(b'{"products":[' + RAW + b"]}", "merchant", BIND, NOW),
            selected,
        )
        for style in api.FORMATS:
            for ko in (True, False):
                result = api.render(selected, style, ko)
                self.assertIn("OW-M1", result)
                for field in (
                    "gla_",
                    "KRW",
                    "700000",
                    "store-1",
                    "2020",
                    "12:04:59",
                    "publishStart",
                ):
                    self.assertNotIn(field, result)
        self.assertIn("10시 02분 21초", api.render(selected, "time", True))
        self.assertEqual(json.loads(api.render(selected, "json")), selected)
        self.assertEqual(
            api.render(selected, "markup").split("<script")[0],
            api.render(selected, "plain"),
        )

    def test_no_silent_rounding(self):
        with self.assertRaises(api.Invalid):
            api.approved(TABLE, "tsv", BIND, NOW)
        for kind, table in (("tsv", TABLE), ("csv", TABLE.replace(b"\t", b","))):
            with self.subTest(kind=kind):
                got = api.approved(table, kind, MINUTE, NOW)
                self.assertEqual(got["validFrom"], "2032-01-02T01:02:00Z")
                for fail in (
                    table + table.splitlines(keepends=True)[1],
                    table.replace(b"KR", b"US"),
                    table.replace(b"en\n", b"ko\n"),
                    table.replace(b"+0900", b""),
                    table.replace(b"12:05", b"10:02"),
                    table.replace(b"link", b"id"),
                    table + b"bad\n",
                    table.replace(b"2032-", b"2033-"),
                ):
                    with self.assertRaises(api.Invalid):
                        api.approved(fail, kind, MINUTE, NOW)

    def test_calendar_precision(self):
        for bad in (
            "2032-04-31T00:00Z",
            "2031-02-29T00:00Z",
            "2032-01-02T01:02",
            "2032-01-02T01:02:03.1Z",
            "2032-01-02T01:02-0000",
            "2032-01-02T01:02+1460",
            "2032-01-02T01:02:60+09:00",
            "2032-01-02T01:02:03-14:01",
            "2032-01-02T24:00Z",
            "2032-01-02T01:02:03Z\n",
            None,
            True,
        ):
            with self.assertRaises(api.Invalid):
                api.parse_time(bad)
        for v in (
            "2032-01-01T20:02:21-05:00",
            "2032-01-02T10:02:21+0900",
            "2032-01-02T01:02:21.000000000Z",
        ):
            self.assertEqual(api.iso(api.parse_time(v)), "2032-01-02T01:02:21Z")

    def test_approval_and_conflicts(self):
        for changes in (
            {"publishStart": 1},
            {"publishStart": False},
            {"contentLanguage": "ko"},
            {"feedLabel": "US"},
            {"offerId": "gla_11"},
            {"sku": "../../bad"},
            {"savedStart": "2032-01-02T01:02:22Z"},
            {"link": "https://another.invalid/"},
            {"link": "https://id@alternative.invalid"},
            {"unknown": True},
        ):
            with self.assertRaises(api.Invalid):
                api.approved(RAW, "merchant", modify(BIND, **changes), NOW)
        with self.assertRaises(api.Invalid):
            api.approved(RAW, "merchant", BIND, "2032-01-02T01:02:21Z")
        for raw in (
            RAW.replace(b'"offerId":', b'"offerId":"x","offerId":'),
            b'{"products":[' + RAW + b"," + RAW + b"]}",
            modify(RAW, nextPageToken="more"),
            b"\xff",
            b"\0",
            b"[" * 1500,
            RAW + b" " * api.LIMIT,
            RAW.replace(b'"link":', b'"disclosureDate":"2032-01-02T01:00Z","link":'),
            RAW.replace(b'"link":', b'"disclosureDate":null,"link":'),
        ):
            with self.assertRaises(api.Invalid):
                api.approved(raw, "merchant", BIND, NOW)

    def test_cli_audit_default_and_diagnostics(self):
        command = [
            sys.executable,
            "-B",
            "-m",
            "tools.sale_times",
            str(EX / "merchant.json"),
            "--input",
            "merchant",
            "--binding",
            str(EX / "binding.json"),
            "--at",
            NOW,
        ]
        result = subprocess.check_output(command, text=True, cwd=EX.parents[1])
        self.assertNotIn("OW-M1", result)
        draft = json.loads(
            subprocess.check_output(command + ["--preview", "json"], cwd=EX.parents[1])
        )
        self.assertEqual(draft, api.approved(RAW, "merchant", BIND, NOW))
        for bad in ("minute.json", "private-input.json"):
            failed = command.copy()
            failed[8] = str(EX / bad)
            result = subprocess.run(
                failed, cwd=EX.parents[1], capture_output=True, text=True, check=False
            )
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(bad, result.stderr)
            self.assertEqual(result.stdout, "")
