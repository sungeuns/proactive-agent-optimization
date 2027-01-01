"""Pass real packaged PHP hook responses through the Python HTTP parser. No sockets or WP site."""

import http.client
import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

from tests import test_bouquet_parse as listing
from tests import test_select_plugin as plugin
from tests.test_sprint import body
from tools import bouquet_kit, packing_kit
from tools import packing as p

W = p.wire
ITEMS = [[i, f"SELECT-{i}", 100000] for i in (11, 12, 13)]


class Shipped(unittest.TestCase):
    def test_both_installers_carry_sprint_and_readers(self):
        for kit in (bouquet_kit, packing_kit):
            with ZipFile(io.BytesIO(kit.package())) as archive:
                self.assertIsNone(archive.testzip())
                for slug in (
                    ["next", "sprint"]
                    if kit is bouquet_kit
                    else ["next", "sprint", "select", "packing"]
                ):
                    name = f"offerwatch-{slug}/offerwatch-{slug}.php"
                    self.assertEqual(
                        archive.read(name),
                        (kit.ROOT / "woocommerce" / name).read_bytes(),
                    )
                if kit is packing_kit:
                    for part in ("packing.py", "packing_wire.py"):
                        self.assertEqual(
                            archive.read("tools/" + part),
                            (kit.ROOT / "tools" / part).read_bytes(),
                        )

    def test_select_lab_watch_never_spends_on_ordinary_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            binary = root / "test.zip"
            binary.write_bytes(packing_kit.package())
            now = int(time.time())
            policy = listing.POLICY | {"times": [now + 30], "until": now + 70}
            home = root / "watch"
            command = [sys.executable, "-I", "-B", binary]
            subprocess.run(
                [
                    *command,
                    "begin",
                    home,
                    "--guest-cart",
                    "--share-list",
                    "--select",
                    "--lab",
                    "22222",
                    "x",
                    "22222",
                    "x",
                ],
                check=True,
                input=p.c.compact(policy),
                capture_output=True,
                timeout=5,
            )
            saved = p.memory.current(home)
            self.assertTrue(saved["lab"])
            self.assertEqual(saved["format"], p.SELECT)
            with (
                patch.object(p.c, "millis", return_value=(now + 31) * 1000),
                patch.object(W.socket, "create_connection") as dial,
            ):
                for action in (p.tick, p.run):
                    with self.assertRaises(ValueError):
                        action(home)
                dial.assert_not_called()
            self.assertEqual(saved, p.memory.current(home))
            p.stop(home)
            self.assertEqual(p.memory.current(home), {"stopped": True})

    def test_opt_in_must_be_boolean(self):
        with tempfile.TemporaryDirectory() as tmp:
            for flag in (1, 0, "yes", "false", None):
                with self.assertRaises(ValueError):
                    p.begin(Path(tmp) / "no", listing.POLICY, select=flag)


class Joined(unittest.TestCase):
    setUpClass = classmethod(plugin.SelectPlugin.setUpClass.__func__)
    run_case = plugin.SelectPlugin.run_case

    def setUp(self):
        with ZipFile(io.BytesIO(packing_kit.package())) as z:
            for slug in ("next", "sprint", "select"):
                z.extract(
                    f"offerwatch-{slug}/offerwatch-{slug}.php", self.dest / "package"
                )
        self.sock = self.enterContext(
            patch.object(W.socket, "create_connection", side_effect=AssertionError)
        )
        link = self.enterContext(patch.object(http.client, "HTTPSConnection"))
        link.side_effect = self.connect
        self.base = int(time.time())
        self.values = [0, 0, 0]
        self.mask = False
        self.added = None
        self.exchanges = []
        self.sent = []

    def connect(self, *args, **kwargs):
        con = Mock()

        def send(method, path, body=None, headers=None):
            self.exchanges.append((method, path, headers, body))

        con.request.side_effect = send
        con.getresponse.side_effect = self.response
        return con

    def response(self):
        method, path, headers, raw = self.exchanges[-1]
        output = {"Cart-Token": "synthetic", "Content-Type": "application/json"}
        status = 200
        if path.startswith(p.c.API + "products?"):
            self.added = None
            data = [self.product(item) for item in ITEMS]
            if self.mask:
                data[0].update(on_sale=False, extensions={})
                data[0]["prices"].update(price="111000", sale_price="")
        else:
            if path.endswith("/add-item"):
                self.added = json.loads(raw)["id"]
                self.assertEqual(json.loads(raw)["quantity"], 1)
                status = 201
            if self.added is None:
                adr = {"country": "KR", "postcode": "04524" if path == W.UPDATE else ""}
                data = {
                    "items": [],
                    "coupons": [],
                    "errors": [],
                    "billing_address": adr,
                    "shipping_address": adr,
                    "totals": {"total_price": "0"},
                }
            else:
                item = ITEMS[self.added - 11]
                row = self.product(item)
                data = body()
                data["items"][0].update(
                    {k: row[k] for k in ("id", "sku", "prices", "extensions")}
                )
                data["shipping_rates"][0]["shipping_rates"][0]["rate_id"] = (
                    "flat_rate:1"
                )
            if W.PACKING in headers:
                fees = dict(zip((11, 12, 13), self.values, strict=True))
                sales = [11, 12, 13]
                if self.mask:
                    if method == "POST":
                        sales = [12, 13]
                    else:
                        fees[11] = None
                packet = self.run_case(
                    zip=True,
                    method=method,
                    nonce=headers[W.PACKING],
                    check=headers.get(W.CHECK),
                    token=headers["Cart-Token"],
                    base=self.base,
                    sales=sales,
                    fees=fees,
                    data=data,
                )
                self.sent.append(
                    (method, packet["fees"], W.PACKING in packet["headers"])
                )
                data = packet["data"]
                output.update(packet["headers"])
        encoded = p.c.compact(data)
        lines = [
            f"HTTP/1.1 {status} OK",
            f"Content-Length: {len(encoded)}",
            *[f"{k}: {v}" for k, v in output.items()],
        ]
        packet = ("\r\n".join(lines) + "\r\n\r\n").encode() + encoded
        response = http.client.HTTPResponse(
            SimpleNamespace(makefile=lambda *a: io.BytesIO(packet)), method=method
        )
        response.begin()
        return response

    def product(self, item):
        return listing.entry(
            item,
            regular_at=self.base - 80,
            end=self.base + 300,
            read=int(time.time()),
            instance=f"12345678-1234-4abc-b000-{item[0]:012d}",
        )

    def setup_watch(self):
        self.exchanges.clear()
        self.sent.clear()
        path = (
            Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "state"
        )
        grant = listing.POLICY | {
            "watch": ITEMS,
            "times": [self.base - 5],
            "until": self.base + 240,
        }
        with patch.object(p.c, "millis", return_value=(self.base - 95) * 1000):
            p.begin(path, grant, select=True)
        return path

    def test_every_combination_of_three_published_fees(self):
        from itertools import product

        for fees in product((0, 1, 2200), repeat=3):
            with self.subTest(fees=fees):
                self.values = fees
                home = self.setup_watch()
                decision = p.run(home)
                if 0 in fees:
                    (one,) = decision["alerts"]
                    self.assertEqual(
                        (one["sku"], one["total"]), (ITEMS[fees.index(0)][1], 100000)
                    )
                    self.assertEqual(
                        self.sent,
                        [("POST", [11, 12, 13], True), ("GET", [11, 12, 13], True)],
                    )
                else:
                    self.assertEqual(decision["state"], "empty")
                    self.assertEqual(self.sent, [("POST", [11, 12, 13], True)])
                self.assertEqual(p.tick(home)["state"], "done")
                self.assertEqual(len(self.exchanges), 5 if 0 in fees else 3)
        self.sock.assert_not_called()

    def test_higher_sale_after_add_with_unknown_fee_hides_lower_result(self):
        self.mask = True
        home = self.setup_watch()
        with self.assertRaises(ValueError):
            p.tick(home)
        self.assertEqual(self.added, 12)
        self.assertEqual(self.sent, [("POST", [12, 13], True), ("GET", [11], False)])
        self.assertEqual(p.tick(home)["alerts"], [])
        self.assertEqual(p.memory.current(home)["spent"], 1)
        self.assertEqual(len(self.exchanges), 5)
        self.sock.assert_not_called()
