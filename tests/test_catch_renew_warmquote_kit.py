"""Local WarmQuote kit checks. Build in memory, irrespective of any released ZIP."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_warmquote_kit as kit
from tools import offerwatch_renew_warmquote as warm

BUCKETS = b"period,public_group,count\n"
TOTALS = b"period,requests,groups,private\n"


class Groups(unittest.TestCase):
    def test_group_ids_are_local_to_period_and_zero_is_private(self):
        raw = BUCKETS + b"1,99,4\n1,0,2\n1,8,3\n1,99,2\n1,0,1\n3,99,4\n1000000,0,7"
        expected = TOTALS + b"1,12,2,3\n3,4,1,0\n1000000,7,0,7"
        self.assertEqual(warm.groups(raw), expected)
        self.assertEqual(
            warm.groups(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n") + b"\r\n"),
            expected,
        )
        report = warm.compare(expected, 50, 7)
        # Floor independently for seven and three redundant public requests.
        self.assertEqual(report["current"]["carts"], 23 - 3 - 1)
        self.assertEqual(report["shared"], {"carts": 13, "us": 13 * 18980 + 3 * 7000})
        self.assertEqual(report["verified"], {"carts": 16, "us": 16 * 18980 + 3 * 7000})

    def test_period_row_and_volume_limits(self):
        self.assertEqual(
            warm.groups(BUCKETS + b"1,1000000,999999\n1,0,1"), TOTALS + b"1,1000000,1,1"
        )
        bulk = BUCKETS + b"1,1,1\n" * 50000
        self.assertEqual(warm.groups(bulk), TOTALS + b"1,50000,1,0")
        periods = BUCKETS + b"".join(f"{i},0,1\n".encode() for i in range(1, 4097))
        self.assertEqual(len(warm.groups(periods).splitlines()), 4097)
        for bad in (
            periods + b"4097,1,1",
            bulk + b"1,1,1",
            BUCKETS + b"1,1,1000000\n1,1,1",
            BUCKETS + b"x" * 1048576,
        ):
            with self.assertRaises(ValueError):
                warm.groups(bad)

    def test_malformed_and_private_columns_rejected(self):
        cases = [
            b"",
            b"1,1,0",
            b"0,1,1",
            b"1,-1,4",
            b"1,1000001,2",
            b"1000001,0,1",
            b"1,01,3",
            b"1,1, 2",
            b"1,1,1.0",
            b'1,"1",2',
            b"1,,2",
            b"1,=A1,2",
            b"1,4,2,profile",
            b"1,1,1\n2,1,2\n1,1,3",
            b"1,4,2\n\n",
            b"1,1,\xff",
        ]
        for body in cases:
            with self.subTest(body=body), self.assertRaises(ValueError):
                warm.groups(BUCKETS + body)
        with self.assertRaises(ValueError):
            warm.groups(TOTALS + b"1,1,1,0")


class Kit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blob = kit.bundle()
        with zipfile.ZipFile(io.BytesIO(cls.blob)) as bundle:
            cls.files = {name: bundle.read(name) for name in bundle.namelist()}

    def test_repeatable_package_and_local_links(self):
        self.assertEqual(self.blob, kit.bundle())
        expected = {
            "WarmQuote.pyz",
            "실습.html",
            "사용법.ko.md",
            "profiles.json",
            "quote.json",
            "quote.html",
            "windows.jsonl",
            "buckets.csv",
            "totals.csv",
            "basket.csv",
            "item.csv",
        }
        with zipfile.ZipFile(io.BytesIO(self.blob)) as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertEqual(bundle.namelist(), sorted(expected))
        self.assertEqual(
            self.files["실습.html"],
            (kit.ROOT / "docs/renew-warmquote.ko.html").read_bytes(),
        )
        guide = self.files["사용법.ko.md"].decode()
        self.assertIn("](실습.html)", guide)
        self.assertNotIn("../docs/renew-warmquote.ko.html", guide)
        with zipfile.ZipFile(io.BytesIO(self.files["WarmQuote.pyz"])) as app:
            self.assertIsNone(app.testzip())
            modules = [
                f"tools/offerwatch_renew_{name}.py"
                for name in (
                    "dailywatch",
                    "offercheck",
                    "offercheck_quote",
                    "quotepulse",
                    "warmquote",
                )
            ]
            self.assertEqual(
                app.namelist(), sorted(["__main__.py", "tools/__init__.py", *modules])
            )
            for module in modules:
                self.assertEqual(app.read(module), (kit.ROOT / module).read_bytes())

    def test_only_aggregate_columns_in_real_examples(self):
        for file, n, g in (("basket.csv", 8250, 8233), ("item.csv", 177009, 99522)):
            header, *lines = self.files[file].splitlines()
            self.assertEqual(header, TOTALS.strip())
            period, requests, groups, private = zip(
                *(map(int, row.split(b",")) for row in lines), strict=True
            )
            self.assertEqual(period, tuple(range(1, 23)))
            self.assertEqual((sum(requests), sum(groups), sum(private)), (n, g, 0))
            self.assertEqual(warm.compare(self.files[file], 100)["current"]["carts"], g)

    def run_zip(self, directory, raw, *args, hold=False):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "WarmQuote.pyz", *args],
            cwd=directory,
            input=raw,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if hold:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((result.stdout, result.stderr), (b"", b"hold\n"))
        else:
            self.assertEqual((result.returncode, result.stderr), (0, b""))
        return result.stdout

    def test_portable_groups_and_cost(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "WarmQuote.pyz").write_bytes(self.files["WarmQuote.pyz"])
            csv = self.run_zip(directory, self.files["buckets.csv"], "groups")
            self.assertEqual(csv, self.files["totals.csv"])
            self.assertEqual(csv, TOTALS + b"1,128,2,16\n2,10,1,6\n")
            cold = json.loads(self.run_zip(directory, csv, "cost", "0", "0"))
            cached = json.loads(self.run_zip(directory, csv, "cost", "100", "1"))
            self.assertEqual(cold["current"], {"carts": 138, "us": 138 * 18980})
            self.assertEqual(cold["shared"], {"carts": 25, "us": 25 * 18980})
            self.assertEqual(cached["current"], cold["shared"])
            self.assertEqual(cached["shared"]["us"], 25 * 18980 + 3000)
            self.run_zip(
                directory, BUCKETS + b"1,7,4\n2,0,1,secret", "groups", hold=True
            )

    def test_portable_quote_and_restarted_follow(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "WarmQuote.pyz").write_bytes(self.files["WarmQuote.pyz"])
            self.assertEqual(
                self.run_zip(directory, self.files["quote.html"], "read"),
                self.files["quote.json"] + b"\n",
            )
            self.assertEqual(
                self.run_zip(directory, self.files["quote.json"], "render"),
                self.files["quote.html"] + b"\n",
            )
            self.run_zip(
                directory, self.files["profiles.json"], "init", "agent.db", "30"
            )
            stream = self.files["windows.jsonl"].splitlines(keepends=True)
            self.assertEqual(len(stream), 21)
            self.assertEqual(
                json.loads(stream[1])["window"]["frame"],
                json.loads(self.files["quote.json"]),
            )
            output = []
            for batch in (stream[:11], stream[11:]):
                raw = self.run_zip(directory, b"".join(batch), "follow", "agent.db")
                output.extend(map(json.loads, raw.splitlines()))
                self.run_zip(
                    directory,
                    self.files["profiles.json"],
                    "init",
                    "agent.db",
                    "30",
                    hold=True,
                )
            self.assertEqual([r["rev"] for r in output], list(range(1, 22)))
            for line, r in zip(stream, output, strict=True):
                if r["rev"] % 2:
                    self.assertEqual((r["entered"], r["inbox"]), ([], {}))
                else:
                    window = json.loads(line)["window"]
                    net = window["frame"]["quote"]["basket_minor"]
                    self.assertLessEqual(net, 280000)
                    self.assertEqual(r["entered"], ["local"])
                    self.assertEqual(
                        r["inbox"],
                        {"local": {"basket_minor": net, "until": window["stop"] - 30}},
                    )
