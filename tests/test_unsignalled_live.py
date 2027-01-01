"""Local scheduler, merchant hints and independent evidence. No external network."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import unsignalled_live as lab
from optional import unsignalled_sweep as sweep
from tools import clock_kit
from tools import store_clock as c

IDENTITY = lab.PRODUCT
ADDRESS = {"country": "KR", "postcode": "04524"}
MONEY = {"currency_code": "KRW", "currency_minor_unit": 0}


def quote(freight=2500, fee=0):
    totals = {
        **MONEY,
        **{
            "total_" + k: "0"
            for k in (
                "fees_tax",
                "tax",
                "discount",
                "items_tax",
                "shipping_tax",
                "discount_tax",
            )
        },
    }
    totals.update(
        total_items="97500",
        total_shipping=str(freight),
        total_fees=str(fee),
        total_price=str(97500 + freight + fee),
    )
    item = {
        "id": 11,
        "sku": "LEAD-B",
        "quantity": 1,
        "type": "simple",
        "variation": [],
        "backorders_allowed": False,
        "totals": {**MONEY, "line_total": "97500"},
    }
    rate = {
        **MONEY,
        "taxes": "0",
        "selected": True,
        "price": str(freight),
        "method_id": "flat_rate",
    }
    return {
        "items_count": 1,
        "needs_shipping": True,
        "has_calculated_shipping": True,
        "items": [item],
        "shipping_address": ADDRESS.copy(),
        "coupons": [],
        "errors": [],
        "shipping_rates": [{"destination": ADDRESS.copy(), "shipping_rates": [rate]}],
        "totals": totals,
    }


class Guest:
    def __init__(self):
        self.traffic = []
        self.calls = []
        self.amount = 4000
        self.abort = None
        self.email = ""
        self.available = True

    def __call__(self, path, token=None, payload=None, *, html=False):
        self.calls.append((path, token, payload))
        if html:
            return lab.content("line", 97500, self.amount, 0), None
        if self.abort:
            self.abort()
        if not self.available:
            raise OSError("offline")
        if path.endswith("add-item"):
            return c.compact(quote(self.amount)), None
        return c.compact(
            {
                "items": [],
                "coupons": [],
                "errors": [],
                "billing_address": {"email": self.email},
                "shipping_address": {"country": "KR"},
            }
        ), "synthetic"


class Device(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve() / "store"
        self.start = 1_800_000_000_000
        self.stamp = self.start
        self.p = lab.policy("line", self.start)
        self.guest = Guest()
        for obj, attr, fn in [
            (c, "millis", lambda: self.stamp),
            (c.memory.time, "time_ns", lambda: self.stamp * 1_000_000),
        ]:
            m = patch.object(obj, attr, fn)
            m.start()
            self.addCleanup(m.stop)

    def tick(self):
        return c.tick(self.folder, lambda _: self.guest)

    def test_missing_seller_grant_and_shortened_approval(self):
        kit = self.folder.parent / "clock.zip"
        kit.write_bytes(clock_kit.package())
        cmd = [sys.executable, "-I", "-B", kit]
        sample = json.loads(subprocess.check_output([*cmd, "demo"], cwd=kit.parent))
        self.assertIn("100,000원", sample["html"])
        for flags in ([], ["--guest"], ["--guest-cart", "--t"]):
            r = subprocess.run(
                [*cmd, "start", self.folder, *flags],
                input=c.compact(self.p),
                capture_output=True,
                check=False,
            )
            self.assertEqual(r.returncode, 2)
            self.assertFalse(self.folder.exists())

    def test_private_configuration_and_one_alert(self):
        c.begin(self.folder, self.p, False)
        self.assertEqual(self.tick()["alerts"], [])
        self.assertEqual(self.tick()["state"], "wait")
        self.assertEqual(len(self.guest.calls), 4)
        self.assertEqual(
            [t[0] for t in self.guest.calls],
            [
                "/product/line/",
                c.API + "cart",
                c.API + "cart/update-customer",
                c.API + "cart/add-item",
            ],
        )
        self.assertEqual(self.guest.calls[-1][2], {"id": 11, "quantity": 1})
        stored = (self.folder / "watch.json").read_text()
        self.assertNotIn("synthetic", stored)
        self.assertNotIn("100000", json.dumps(self.guest.calls))
        self.stamp += 7000
        self.assertEqual(self.tick()["state"], "skip")
        self.guest.amount = 2500
        self.stamp += 7000
        self.assertEqual(self.tick()["alerts"][0]["total"], 100000)
        self.stamp += 7000
        self.assertEqual(self.tick()["state"], "done")
        c.end(self.folder)
        self.assertEqual(c.memory.current(self.folder), {"stopped": True})

    def test_revoke_while_requesting_and_no_further_calls(self):
        c.begin(self.folder, self.p, True)
        self.guest.abort = lambda: c.end(self.folder)
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(len(self.guest.calls), 2)
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(len(self.guest.calls), 2)

    def test_session_reuse_rejected_before_post(self):
        c.begin(self.folder, self.p, True)
        self.guest.email = "example"
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(len(self.guest.calls), 2)
        self.assertTrue(all(t[2] is None for t in self.guest.calls))

    def test_failed_cart_cannot_exceed_cap_or_advance_state(self):
        c.begin(self.folder, self.p | {"budget": 1}, True)
        self.guest.available = False
        with self.assertRaises(OSError):
            self.tick()
        self.guest.available = True
        self.stamp += 7000
        self.assertEqual(self.tick()["state"], "done")
        self.assertEqual(
            c.memory.current(self.folder / "private")["history"]["11"], [None, 0, 0]
        )

    def test_expired_consent_and_restricted_lab(self):
        c.begin(self.folder, self.p, True)
        self.stamp += 300000
        with self.assertRaises(ValueError):
            self.tick()
        self.assertFalse(self.guest.calls)
        with self.assertRaises(ValueError):
            c.HTTPS("https://merchant.example", (8443, None))
        c.end(self.folder)

    def test_policy(self):
        for bad in (
            {"path": "/product/other?check=1/"},
            {"path": "https://other.example/product/x/"},
            {"path": "/product/../"},
            {"postal": "0"},
            {"budget": True},
            {"budget": 101},
            {"interval": 0},
            {"origin": "https://store.example:443"},
            {"item": [11, "LEAD-B", False]},
            {"origin": "https://user@shop.example"},
            {"origin": "https://127.0.0.1"},
            {"method": "unknown"},
            {"extra": True},
            {"until": self.stamp // 1000},
        ):
            with self.assertRaises(ValueError):
                c.begin(self.folder, self.p | bad, True)
            self.assertFalse(self.folder.exists())


class Shop(unittest.TestCase):
    def test_same_goods_public_hints(self):
        normal = lab.content("plain", 97500, 2500, 0)
        self.assertEqual(c.hint(normal, IDENTITY, "auto")[:2], ("text", None))
        self.assertEqual(c.hint(normal, IDENTITY, "template")[:2], ("template", 100000))
        for k in ("line", "schema"):
            html = lab.content(k, 97500, 2500, 0)
            self.assertEqual(c.hint(html, IDENTITY, "auto")[:2], (k, 100000))
            self.assertEqual(
                c.hint(lab.content(k, 97500, 2500, 2200), IDENTITY, "auto")[0], "text"
            )
        self.assertEqual(
            c.hint(lab.content("plain", 97500, 2500, 2200), IDENTITY, "template")[1],
            102200,
        )
        with self.assertRaises(ValueError):
            c.hint(normal, [10, "LEAD-A", 100000], "auto")
        with self.assertRaises(ValueError):
            c.snippet("bad<script>", 97500, 2500, "schema")
        links = lab.content("schema", 97500, 2500, 0)
        self.assertEqual(
            c.hint(links, IDENTITY, "auto")[2], c.hint(normal, IDENTITY, "auto")[2]
        )

    def test_unconfirmed_schema_never_sets_confirmed_total(self):
        html = lab.content("schema", 97500, 2500, 0)
        for raw in (
            html + html,
            html.replace(b'"KR"', b'"JP"'),
            html.replace(b'"KRW"', b'"USD"'),
            html.replace(b'"sku":"LEAD-B"', b'"sku":"LEAD-A"'),
            html.replace(b'"value":2500', b'"value":true'),
            html.replace(b'"value":2500', b'"value":0,"value":2500'),
        ):
            self.assertIsNone(c.hint(raw, IDENTITY, "auto")[1])

    def test_denied_cart_mutations(self):
        self.assertEqual(
            c.decode_cart(quote(fee=2200), IDENTITY, "04524"),
            [97500, 2500, 2200, 102200],
        )
        for path, v in [
            ("errors", ["warning"]),
            ("coupons", [{}]),
            ("items_count", True),
            ("items.0.id", 10),
            ("items.0.sku", "OTHER"),
            ("items.0.quantity", True),
            ("items.0.type", "bundle"),
            ("items.0.variation", ["other"]),
            ("items.0.backorders_allowed", True),
            ("shipping_address.postcode", "00000"),
            ("shipping_address.country", "JP"),
            ("shipping_rates.0.destination.country", "JP"),
            ("shipping_rates.0.destination.postcode", "00000"),
            ("shipping_rates.0.shipping_rates.0.currency_code", "USD"),
            ("shipping_rates.0.shipping_rates.0.price", "2499"),
            ("shipping_rates.0.shipping_rates.0.taxes", "1"),
            ("shipping_rates.0.shipping_rates.0.selected", False),
            ("totals.total_price", "99999"),
            ("totals.currency_minor_unit", False),
            ("totals.total_items_tax", "1"),
            ("items.0.totals.line_total", "12000"),
            ("totals.total_discount", "1000"),
            ("totals.total_shipping", "0"),
        ]:
            d = quote()
            cursor = d
            parts = path.split(".")
            for key in parts[:-1]:
                cursor = cursor[int(key) if key.isdigit() else key]
            cursor[parts[-1]] = v
            with self.subTest(path=path), self.assertRaises(ValueError):
                c.decode_cart(d, IDENTITY, "04524")


class Saved(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.OUT.read_bytes())

    def test_screen_and_network_checks(self):
        results = lab.verify(self.data)
        self.assertEqual([results[k]["hits"] for k in lab.ARMS], [1, 2, 2, 2, 2, 0])
        self.assertEqual([results[k]["quotes"] for k in lab.ARMS], [4, 4, 4, 4, 7, 4])
        self.assertTrue(all(not v["flags"] for v in results.values()))

    def test_wrong_pixels_and_false_timings(self):
        bad = copy.deepcopy(self.data)
        bad["screens"][1]["states"][1][1] = "wrong"
        result = lab.verify(bad)
        self.assertIn("incorrect", result["schema"]["flags"])
        self.assertEqual(result["schema"]["hits"], 1)
        for k, v in (
            ("at", 0),
            ("values", [1, 2, 3, 4]),
            ("digest", "wrong"),
            ("spent", 40),
        ):
            corrupted = copy.deepcopy(self.data)
            corrupted["lanes"]["schema"]["ticks"][0]["reply"][k] = v
            with self.assertRaises(ValueError):
                lab.verify(corrupted)

    def test_separate_fresh_and_delayed_paths(self):
        data = json.loads(lab.DELAYED.read_bytes())
        scores = lab.verify(data, lag=True)
        self.assertEqual(
            [scores[k]["hits"] for k in lab.FOLLOWUP], [1, 1, 1, 2, 2, 2, 2, 1]
        )
        self.assertTrue(all(not row["flags"] for row in scores.values()))
        self.assertEqual(scores["line-30-30"]["quotes"], 3)
        self.assertEqual(scores["plain-30-30"]["quotes"], 4)
        data["lanes"]["line-30-30"]["ticks"][1]["reply"]["digest"] = data["lanes"][
            "line-30-0"
        ]["ticks"][1]["reply"]["digest"]
        with self.assertRaises(ValueError):
            lab.verify(data, lag=True)

    def test_coverage_and_lag(self):
        archive = json.loads(sweep.OUT.read_bytes())
        self.assertEqual(archive, sweep.simulate_all(self.data))
        rows = archive["rows"]
        self.assertEqual(len(rows), 840)
        self.assertEqual(sum(r[1] for r in rows), 26376)
        for _, period, cap, _, both, a, b, used, _ in rows:
            self.assertLessEqual(both, min(a, b))
            self.assertLessEqual(max(a, b), period)
            self.assertLessEqual(used, period * cap)
        results = {tuple(r[:4]): r[4] for r in rows}
        self.assertEqual([results[d, 30, 4, "line"] for d in (0, 7, 30)], [28, 27, 0])
        self.assertEqual(
            [results[0, 30, 7, k] for k in ("plain", "schema", "line")], [30] * 3
        )
