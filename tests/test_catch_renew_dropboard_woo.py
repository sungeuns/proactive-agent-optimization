"""Check WP-CLI snapshots against separate Woo guest requests without a live store."""

import copy
import datetime as dt
import hashlib
import json
import subprocess
import sys
import unittest

from optional import catch_renew_dropboard_woo as woo
from tools import offerwatch_renew_dropboard as board


class DropBoardWooTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = woo.read()
        cls.frames = cls.doc["shop"]["frames"]
        cls.exported = [row for row in cls.frames if row["read"]]
        cls.raw = woo.csv_bytes()
        cls.shop, cls.days = board.parse(cls.raw)

    def test_cart_projection_is_byte_identical(self):
        self.assertEqual((len(self.frames), len(self.exported)), (30, 26))
        header = b"day,shop,sku,price_minor\n"
        rows = []
        for i, f in enumerate(self.exported, 1):
            expected = []
            for sku, cart in sorted(f["carts"].items()):
                if cart["status"] == 201:
                    total = cart["result"]["total_price"]
                    expected.append(f"2026-01-{i:02},Lab,{sku},{total}\n".encode())
            self.assertEqual(f["read"]["csv"].encode(), header + b"".join(expected))
            rows.extend(expected)
        self.assertEqual(self.raw, header + b"".join(rows))
        self.assertEqual((len(rows), len(self.raw), self.shop), (206, 5574, "Lab"))
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), woo.CSV_PIN)
        self.assertNotIn(b"OW-Z", self.raw)

    def test_multiple_reductions_and_reentry(self):
        def row(i):
            return self.days[dt.date(2026, 1, i).toordinal()]

        self.assertEqual(
            [row(i)["OW-A"] for i in range(3, 10)],
            [115000, 110000, 105000, 100000, 100000, 120000, 100000],
        )
        for cap, expected in [(100000, 4), (110000, 8), (115000, 8)]:
            hits = [
                (d, k)
                for d, r in self.days.items()
                for k, v in r.items()
                if v <= cap < self.days.get(d - 1, {}).get(k, 0)
            ]
            self.assertEqual(len(hits), expected)
        self.assertEqual(
            [row(i)["OW-E"] for i in range(17, 20)], [110000, 120000, 110000]
        )
        self.assertEqual([row(i)["OW-F"] for i in (20, 21)], [109000, 100000])

    def test_stock_gap_and_visibility(self):
        for day, sku in ((12, "OW-B"), (23, "OW-G")):
            frame = self.exported[day - 1]
            _, price, in_stock, purchasable, markup = frame["listing"]["items"][sku]
            self.assertIn(f"{int(price):,}", markup)
            self.assertEqual(
                (in_stock, purchasable, frame["carts"][sku]["status"]),
                (False, True, 400),
            )
            self.assertNotIn(sku, frame["read"]["csv"])
            at = dt.date(2026, 1, day).toordinal()
            self.assertEqual(self.days[at - 1][sku], self.days[at + 1][sku])
            self.assertNotIn(sku, self.days[at])
            self.assertFalse(
                any(r["sku"] == sku for r in board.proof("Lab", self.days, at + 1))
            )
        self.assertEqual(self.doc["shop"]["badDay"], [1, 0])
        guards = self.doc["shop"]["guards"]
        self.assertTrue(
            all(guards[k] == [] for k in ["fee", "tax", "currency", "shipping"])
        )
        self.assertNotIn("OW-H", guards["hidden"][0])

    def test_callbacks_and_deliberate_losses(self):
        noop = [f for f in self.frames if f["write"] and not f["write"]["changes"]]
        self.assertEqual([f["step"] for f in noop], ["A120", "A100", "H120"])
        self.assertTrue(all(f["read"] and f["write"]["signals"] for f in noop))
        self.assertEqual(
            [f["step"] for f in self.frames if not f["read"]],
            ["C105!", "D100!", "D120!", "Z105"],
        )
        result = woo.audit(self.doc)
        self.assertEqual(
            (result["approved_signals"], result["guest_carts"], result["unavailable"]),
            (24, 240, 2),
        )
        r = result["replay_110000"]
        self.assertEqual([r[k]["reads"] for k in r], [5, 22, 26, 30])
        self.assertEqual([r[k]["detected"] for k in r], [4, 8, 8, 9])
        self.assertEqual(r["signal"]["later"], [("OW-C", 15, 20)])
        self.assertEqual(r["both"]["later"], [("OW-C", 15, 16)])
        self.assertEqual(r["both"]["missed"], [("OW-D", 17)])
        self.assertEqual(r["timer"]["unsupported"], [("OW-B", 16), ("OW-G", 30)])

    def test_tamper_is_rejected_even_without_archive_pin(self):
        for path, val in [
            (("sources", "tools/offerwatch_renew_dropboard_woo.php"), "modified"),
            (("shop", "frames", 0, "read", "csv"), "appended,fields\n"),
            (("shop", "frames", 1, "write", "signals"), []),
            (("shop", "frames", 2, "read"), None),
            (("shop", "frames", 3, "read", "begin"), 1),
            (("shop", "frames", 3, "listing", "items", "OW-A", 2), 1),
            (("shop", "frames", 4, "listing", "items", "OW-A", 4), "other"),
            (("shop", "frames", 5, "carts", "OW-A", "result", "total_price"), "100001"),
            (
                ("shop", "frames", 6, "carts", "OW-A", "result", "total_shipping"),
                "4000",
            ),
            (("shop", "frames", 11, "carts", "OW-B", "status"), 201),
            (("shop", "frames", 14, "read"), self.exported[0]["read"]),
            (("shop", "frames", 27, "write", "signals"), [1]),
            (("shop", "guards", "fee"), ["unexpected"]),
            (("shop", "close"), [1, 0, 0]),
        ]:
            with self.subTest(path=path):
                data = cursor = copy.deepcopy(self.doc)
                for name in path[:-1]:
                    cursor = cursor[name]
                cursor[path[-1]] = val
                with self.assertRaises(ValueError):
                    woo.audit(data)

    def test_cli_outputs(self):
        def cli(*args):
            return subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "-S",
                    "-m",
                    "optional.catch_renew_dropboard_woo",
                    *args,
                ],
                cwd=woo.capture.ROOT,
            )

        self.assertEqual(cli("--csv"), self.raw)
        self.assertEqual(json.loads(cli())["sha256"], woo.CSV_PIN)
