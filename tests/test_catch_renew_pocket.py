"""Opt-in, packet/receipt binding, restart and real multi-process consumption."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_pocket as audit
from optional import catch_renew_pocket_clock as clock
from optional import catch_renew_pocket_kit as kit
from tools import offerwatch_renew_pocket as device
from tools import offerwatch_renew_pocket_demo as demo
from tools import offerwatch_renew_pocket_woo as woo


class PrivateDevice(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.db = Path(home.name).resolve() / "private.db"
        self.base = device.now() - 6800
        self.key = ["shop-kr", "WX-101", "63122"]
        self.first = self.sheet(1)
        self.full = self.sheet(1, 2, 3, 4)
        device.start(self.db, self.first, 100000, True)

    def sheet(self, *ix):
        return demo.sheet(self.key, self.base, ix)

    def receipt(self, r, **extra):
        return {
            "scope": self.key,
            "ticket": r["ticket"],
            "revision": 4,
            "checked": device.now(),
            "until": self.base + 20000,
            "unit": 95000,
            "fee": 4000,
            "available": True,
            **extra,
        }

    def test_gaps(self):
        r = device.sync(self.db, self.sheet(1, 3, 4))
        self.assertEqual(r, {"status": "incomplete", "missing": 1, "next": 2})
        req = device.sync(self.db, self.sheet(2, 4))
        self.assertEqual(req["status"], "ask")
        self.assertEqual(device.sync(self.db, self.full), req)
        self.assertEqual(device.confirm(self.db, self.receipt(req))["total"], 99000)
        self.assertEqual(device.sync(self.db, self.full)["status"], "queued")
        self.assertEqual(device.inbox(self.db), device.take(self.db))
        self.assertEqual(device.sync(self.db, self.full)["status"], "skip")
        self.assertEqual(device.take(self.db), device.EMPTY)
        self.assertEqual(device.sync(self.db, self.sheet(5, 6))["status"], "ask")

    def test_compact_feed(self):
        raw = device.p.pack(device.postage.publish(self.full))
        req = device.sync(self.db, raw)
        self.assertEqual(req["status"], "ask")
        self.assertEqual(device.confirm(self.db, self.receipt(req))["total"], 99000)
        self.assertEqual(device.take(self.db)["total"], 99000)
        self.assertEqual(device.sync(self.db, raw)["status"], "skip")

    def test_scope_and_conflict(self):
        req = device.sync(self.db, self.full)
        device.confirm(self.db, self.receipt(req))
        self.assertEqual(
            device.sync(self.db, self.full.replace("3001", "3000"))["status"], "hold"
        )
        self.assertEqual(device.inbox(self.db), device.EMPTY)
        for src in (
            self.first,
            self.sheet(2, 2, 4),
            self.full.replace("63122", "04524"),
            self.full.replace("WX-101", "WX-102"),
            self.full.replace("3001", "0.00"),
        ):
            self.assertEqual(device.sync(self.db, src)["status"], "hold")
        self.assertEqual(device.sync(self.db, self.full)["status"], "ask")

    def test_expired_offer(self):
        req = device.sync(self.db, self.full)
        response = device.confirm(self.db, self.receipt(req))
        with patch.object(device, "now", return_value=response["until"]):
            self.assertEqual(device.inbox(self.db), device.EMPTY)
            self.assertEqual(device.take(self.db), device.EMPTY)
        with patch.object(device, "now", return_value=self.base + 40000):
            self.assertEqual(device.sync(self.db, self.full)["status"], "hold")

    def test_consent_required(self):
        with self.assertRaises(ValueError):
            device.start(self.db.with_name("other.db"), self.first, 100000, False)
        with self.assertRaises(FileExistsError):
            device.start(self.db, self.first, 100000, True)
        request = device.sync(self.db, self.full)
        device.revoke(self.db)
        self.assertEqual(
            device.confirm(self.db, self.receipt(request))["status"], "revoked"
        )
        self.assertEqual(device.sync(self.db, self.full)["status"], "revoked")
        self.assertEqual(device.inbox(self.db), device.EMPTY)

    def test_confirmation(self):
        cases = [
            ({"revision": 3}, "hold"),
            ({"fee": 5001}, "skip"),
            ({"fee": 4001}, "refresh"),
            ({"available": False}, "skip"),
            ({"scope": ["shop-kr", "WX-101", "04524"]}, "hold"),
            ({"checked": self.base + 4500}, "hold"),
            ({"until": device.now() + 1000}, "hold"),
        ]
        for overrides, expected in cases:
            req = device.sync(self.db, self.full)
            self.assertEqual(
                device.confirm(self.db, self.receipt(req, **overrides))["status"],
                expected,
            )
            self.assertEqual(device.inbox(self.db), device.EMPTY)
            with self.assertRaises(ValueError):
                device.confirm(self.db, self.receipt(req))

    def test_late(self):
        earlier = device.sync(self.db, self.full)
        latest = device.sync(self.db, self.sheet(5, 6))
        self.assertNotEqual(earlier["ticket"], latest["ticket"])
        with self.assertRaises(ValueError):
            device.confirm(self.db, self.receipt(earlier))
        result = device.confirm(self.db, self.receipt(latest, revision=6, unit=94000))
        self.assertEqual(result["total"], 98000)

    def test_revoke_during_verification(self):
        req = device.sync(self.db, self.full)

        def race(*args):
            device.revoke(self.db)
            return [95000, 4000, 99000]

        with patch.object(woo, "guest", side_effect=race):
            _, r = woo.verify(self.db, req, None, self.key, 1)
        self.assertEqual(r["status"], "revoked")
        self.assertEqual(device.take(self.db), device.EMPTY)

    def test_multi_process(self):
        req = device.sync(self.db, self.full)
        device.confirm(self.db, self.receipt(req))
        root = self.db.parent
        app = root / "OfferWatch-Pocket.pyz"
        app.write_bytes(kit.package())

        def batch(verb):
            cmd = [sys.executable, "-B", "-S", "-I", str(app), verb, str(self.db)]
            procs = [
                subprocess.Popen(
                    cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE
                )
                for _ in range(8)
            ]
            outputs = [p.communicate(timeout=20) for p in procs]
            self.assertTrue(all(p.returncode == 0 for p in procs), outputs)
            return [json.loads(out)["status"] for out, _ in outputs]

        self.assertEqual(batch("read"), ["ready"] * 8)
        self.assertCountEqual(batch("take"), ["empty"] * 7 + ["ready"])
        self.assertEqual(batch("read"), ["empty"] * 8)

    def test_aborted_transaction(self):
        req = device.sync(self.db, self.full)
        device.confirm(self.db, self.receipt(req))
        code = "import os,sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('BEGIN IMMEDIATE'); c.execute('DELETE FROM watch'); os._exit(41)"
        r = subprocess.run(
            [sys.executable, "-B", "-I", "-S", "-c", code, str(self.db)],
            check=False,
            timeout=8,
        )
        self.assertEqual(r.returncode, 41)
        self.assertEqual(device.take(self.db)["total"], 99000)
        self.assertEqual(device.take(self.db), device.EMPTY)


class AuditTests(unittest.TestCase):
    def test_cart(self):
        doc = {
            "shipping_address": {"country": "KR", "postcode": "63122"},
            "needs_shipping": True,
            "has_calculated_shipping": True,
            "items_count": 1,
            "errors": [],
            "coupons": [],
            "items": [
                {
                    "id": 12,
                    "sku": "WX-101",
                    "quantity": 1,
                    "variation": [],
                    "backorders_allowed": False,
                    "show_backorder_badge": False,
                    "quantity_limits": {"minimum": 1, "maximum": 2},
                    "prices": {"price": "95000"},
                    "totals": {"line_total": "95000"},
                }
            ],
            "totals": {
                "currency_code": "KRW",
                "currency_minor_unit": 0,
                "total_fees": "0",
                "total_discount": "0",
                "total_tax": "0",
                "total_items": "95000",
                "total_shipping": "4000",
                "total_price": "99000",
            },
            "shipping_rates": [
                {
                    "shipping_rates": [
                        {"selected": True, "currency_code": "KRW", "price": "4000"}
                    ]
                }
            ],
        }
        args = ("WX-101", 12, "63122")
        self.assertEqual(woo.project(doc, *args), [95000, 4000, 99000])
        for key, val in [
            ("total_price", "99001"),
            ("total_fees", "1"),
            ("currency_code", "USD"),
            ("total_items", "95001"),
        ]:
            child = copy.deepcopy(doc)
            child["totals"][key] = val
            with self.assertRaises(ValueError):
                woo.project(child, *args)
        with self.assertRaises(ValueError):
            woo.project(doc, "WX-101", 12, "04524")

    def test_replay(self):
        r = audit.totals(audit.verified())
        self.assertEqual(
            r["live"], {"valid": 14, "asked": 16, "more": 24, "actions": 244}
        )
        self.assertEqual(
            [x["hit"] for x in r["masks"].values()], [0, 14, 36, 32, 54, 56, 56]
        )
        self.assertEqual(
            [x["false"] for x in r["masks"].values()], [0, 0, 24, 0, 0, 0, 0]
        )
        self.assertEqual(
            [x["more"] for x in r["masks"].values()], [0, 0, 0, 0, 72, 90, 128]
        )

    def test_waiver(self):
        record = json.loads(audit.OUT.read_bytes())
        record["main"]["cases"][6]["buyers"][0]["actions"][3][4]["status"] = "watching"
        with self.assertRaises(ValueError):
            audit.audit(record)

    def test_schedule(self):
        ticks = clock.verified()
        self.assertEqual([j for j, t in enumerate(ticks) if t[-1]], [0, 2, 4])
        record = json.loads(clock.OUT.read_bytes())
        record["main"]["cases"][1]["repeat"] = {"status": "ready"}
        with self.assertRaises(ValueError):
            clock.audit(record)

    def test_package(self):
        self.assertEqual(kit.UI.read_bytes(), kit.screen())
        self.assertEqual(
            audit.sha(kit.package()), json.loads(clock.OUT.read_bytes())["main"]["app"]
        )
        self.assertEqual(demo.run()["repeat"], "skip")
