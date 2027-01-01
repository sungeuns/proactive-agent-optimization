import json
import random
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_firstreturn as run
from optional import catch_renew_firstreturn_host as host
from tools import offerwatch_renew_firstreturn as app
from tools import offerwatch_renew_firstreturn_mcp as mcp


class Record(unittest.TestCase):
    def test_observed(self):
        r = run.frozen()
        self.assertEqual(
            [r["arms"][a]["before_deadline"] for a in run.ARMS],
            [10, 11, 12, 22, 24, 24],
        )
        self.assertEqual((r["false_cards"], r["second_cards"]), (0, 0))
        self.assertEqual(r["to_steps"]["json"], {"gained": 13, "lost": 0})

    def test_mutation(self):
        for change in ("decision", "bytes", "ms", "pages"):
            report = json.loads(run.trial.OUT.read_bytes())
            report["rows"][1]["arms"]["steps"][change] = 0
            with self.assertRaises(ValueError):
                run.summarize(report)

    def test_clock_and_receipt(self):
        for part in ("begin", "status", "amount", "units", "last", "validUntil"):
            report = json.loads(run.trial.OUT.read_bytes())
            report["rows"][1]["first_carts"][0][1][part] = 0
            with self.assertRaises(ValueError):
                run.summarize(report)
        row = json.loads(run.trial.OUT.read_bytes())["rows"][1]
        ms = row["arms"]["steps"]["ms"]
        self.assertFalse(run.valid(row, "steps", ms))
        self.assertTrue(run.valid(row, "steps", ms + 1))

    def test_resource(self):
        self.assertEqual(len(host.frozen()["sessions"]), 7)
        doc = json.loads(host.lab.OUT.read_bytes())
        doc["observed"]["sessions"][2]["local"]["status"] = "card"
        with self.assertRaises(ValueError):
            host.verify(doc)
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "public.json"
            req = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "resources/read",
                "params": {"uri": mcp.URI},
            }

            def read():
                return json.loads(mcp.rpc(page, req)["result"]["contents"][0]["text"])

            self.assertEqual(read(), {"status": "hold"})
            data = app.publish("foo", "x", 5, [125, 90])
            page.write_text(app.encode(data))
            self.assertEqual(read(), data)
            for malformed in (
                "{",
                app.encode(data | {"price": 100}).replace("100", "0"),
                json.dumps(data | {"extra": "secret"}),
                '{"price":3,"price":4}',
            ):
                page.write_text(malformed)
                self.assertEqual(read(), {"status": "hold"})
            self.assertIn(
                "error", mcp.rpc(page, req | {"params": {"uri": "unrelated"}})
            )
            self.assertIn("error", mcp.rpc(page, req | {"method": "tools/call"}))


class Agent(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "app.db"
        app.setup(self.path, "demo", "a", 1, 100, 110)
        self.page = app.publish("demo", "a", 1, [100, 120, 100])
        self.q = {
            "store": "demo",
            "sku": "a",
            "currency": "KRW",
            "last": 3,
            "units": 1,
            "status": 201,
            "amount": 110,
            "validUntil": 900,
        }

    def test_interval(self):
        self.assertEqual(app.settle(self.path, self.page)["status"], "check")
        self.assertEqual(
            app.settle(self.path, self.page, self.q, 900)["status"], "expired"
        )
        self.assertEqual(
            app.settle(self.path, self.page, self.q | {"amount": 111}, 895)["status"],
            "fee",
        )
        self.assertEqual(
            app.settle(
                self.path, self.page, self.q | {"amount": None, "status": 400}, 897
            )["status"],
            "unavailable",
        )
        self.assertEqual(
            app.settle(self.path, self.page, self.q, 899)["status"], "card"
        )
        self.assertEqual(
            app.settle(self.path, self.page, self.q, 899)["status"], "seen"
        )
        self.assertEqual(
            app.settle(self.path, app.publish("demo", "a", 2, [120]))["status"], "older"
        )

    def test_exhaustive_against_raw(self):
        rng = random.Random(354)
        for _ in range(3000):
            first = rng.randint(1, 10)
            a = [rng.randint(1, 30) for _ in range(rng.randint(2, 45))]
            i = rng.randrange(len(a) - 1)
            cap = rng.randint(1, 30)
            rec = app.publish("one", "bag", first, a)
            out = app.candidate(("one", "bag", first + i, a[i], cap, 1), rec)
            self.assertEqual(
                out, "above" if a[-1] > cap else "check" if max(a[i:]) > cap else "same"
            )

    def test_breaks(self):
        self.assertEqual(
            app.settle(self.path, app.publish("demo", "a", 3, [80]))["status"], "gap"
        )
        for page in [
            self.page | {"last": True},
            self.page | {"price": True},
            self.page | {"sku": "b"},
            self.page | {"store": "two"},
            self.page | {"higher": [[2, 99]]},
            self.page | {"higher": [[2, 145], [1, 112]]},
            self.page | {"currency": "JPY"},
        ]:
            with self.assertRaises(ValueError):
                app.settle(self.path, page)
        with self.assertRaises(ValueError):
            app.read_json('{"first":1,"first":2}')
        app.stop(self.path)
        self.assertEqual(
            app.settle(self.path, self.page, self.q, 899), {"status": "off"}
        )

    def test_consistent_quote(self):
        for field, value in (
            ("units", True),
            ("last", 2),
            ("units", 2),
            ("currency", "USD"),
            ("status", 200),
            ("amount", 0),
            ("amount", 99),
            ("amount", 1.5),
        ):
            with self.assertRaises(ValueError):
                app.settle(self.path, self.page, self.q | {field: value}, 899)
        self.assertEqual(app.state(self.path)[2], 1)
        self.assertEqual(app.settle(self.path, self.page, self.q, 899)["amount"], 110)
