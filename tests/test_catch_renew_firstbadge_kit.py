"""Exercise the portable watch and both levels of the trial package."""

import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_firstbadge_kit as kit
from tools import offerwatch_renew_firstbadge_watch as agent


class Watch(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(kit.source("examples/firstbadge-watch.json"))

    def evaluate(self, obj):
        return agent.evaluate(json.dumps(obj).encode())

    def test_conditions(self):
        self.assertEqual(self.evaluate(self.data), "check")
        for field, value in (
            ("enabled", 1),
            ("id", 11),
            ("sku", "OW-F"),
            ("price", 104000),
            ("cursor", 4),
            ("store", "new"),
            ("cap", True),
        ):
            obj = copy.deepcopy(self.data)
            obj["watch"][field] = value
            self.assertEqual(self.evaluate(obj), "unknown")
        self.data["watch"]["cursor"] = 3
        self.assertEqual(self.evaluate(self.data), "quiet")
        self.data["watch"]["enabled"] = False
        self.assertEqual(self.evaluate(self.data), "off")

    def test_listing(self):
        for path, v in (
            (("prices", "price"), 105000),
            (("prices", "price"), "105001"),
            (("prices", "currency_code"), "USD"),
            (("prices", "currency_minor_unit"), False),
            (("is_purchasable",), False),
            (("is_in_stock",), False),
            (("extensions",), {}),
            (("extensions", kit.agent.SLUG, "first"), 2),
            (("id",), True),
            (("sku",), "OW-D0"),
        ):
            obj = copy.deepcopy(self.data)
            item = obj["products"][0]
            for k in path[:-1]:
                item = item[k]
            item[path[-1]] = v
            self.assertEqual(self.evaluate(obj), "unknown")
        self.data["products"] *= 2
        self.assertEqual(self.evaluate(self.data), "unknown")

    def test_bad_data(self):
        for b in (
            b"",
            b"[]",
            b"{}",
            b'{"products":[],"products":[]}',
            b"[" * 2000,
            b"a" * 4000001,
            b"\xff",
        ):
            self.assertEqual(agent.evaluate(b), "unknown")

    def test_guest(self):
        data = json.loads(kit.agent.OUT.read_bytes())
        self.assertEqual(
            kit.agent.validate(data),
            [
                {"quiet": 24},
                {"quiet": 12, "check": 12},
                {"quiet": 11, "unknown": 2, "check": 11},
            ],
        )
        data["changed"][0]["prices"]["price"] = "105001"
        with self.assertRaises(ValueError):
            kit.agent.validate(data)

    def test_kit(self):
        with (
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
            tempfile.TemporaryDirectory() as d,
        ):
            self.assertEqual(len(z.namelist()), 9)
            self.assertTrue(all(Path(n).name == n for n in z.namelist()))
            z.extractall(d)
            with zipfile.ZipFile(Path(d) / "offerwatch-firstbadge.zip") as plugin:
                p = "offerwatch-firstbadge/offerwatch-firstbadge.php"
                self.assertEqual(plugin.namelist(), [p])
                self.assertEqual(plugin.read(p), kit.source("woocommerce/" + p))
            for cmd, raw, expected in [
                (
                    ["Watch.py"],
                    z.read("watch.json"),
                    '{"decision": "check", "sent": 0}',
                ),
                (
                    ["Badge.py", "make"],
                    z.read("example.json"),
                    json.loads(z.read("cases.json"))[0]["html"],
                ),
            ]:
                result = subprocess.check_output(
                    [sys.executable, "-B", "-S", *cmd], input=raw, cwd=d
                )
                self.assertEqual(result.decode().strip(), expected)
