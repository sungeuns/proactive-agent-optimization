"""Local merchant, agent and packaged checks. No live site or desktop required."""

import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_batch_kit as kit
from optional import catch_notice as live
from optional import catch_notice_replay as replay
from tools import offerwatch_catch_notice as reader
from tools import offerwatch_catch_notice_changes as signals

w = reader.w
RESULTS = {
    "WX-1": "matched",
    "WX-2": "matched",
    "WX-3": "no_discount",
    "WX-4": "too_late",
    "WX-5": "price_changed",
    "WX-6": "matched",
}


def recorded():
    return json.loads(live.FILE.read_bytes())


def example():
    return live.example(recorded())


class Current(unittest.TestCase):
    def test_pair_and_decisions(self):
        for run in live.pair():
            methods = run["report"]
            self.assertEqual(
                methods["list"], {"good": ["WX-1", "WX-2", "WX-6"], "bad": []}
            )
            self.assertEqual(methods["jsonld"], methods["list"])
            self.assertEqual(methods["price"], {"good": ["WX-1"], "bad": ["WX-4"]})
            self.assertEqual(len(methods["before"]["bad"]), 3)
        obj = example()
        obj["products"].reverse()
        actual = reader.review(**obj)
        self.assertEqual({s: r["status"] for s, r in actual.items()}, RESULTS)

    def test_cannot_relabel_cached_responses(self):
        doc = recorded()
        doc["lists"][1]["raw"] = doc["lists"][0]["raw"]
        with self.assertRaises((ValueError, AssertionError)):
            live.verify(doc)
        obj = example()
        obj["requested_ms"] = obj["entries"]["WX-1"]["bill"]["checked_ms"] - 1
        self.assertEqual(reader.review(**obj)["WX-1"]["status"], "stale")

    def test_consent_freshness_and_guards(self):
        obj = example()
        for bad in (
            {"fresh": 1},
            {"consent": False},
            {"now_ms": obj["observed_ms"] - 1},
            {"requested_ms": obj["observed_ms"] + 1},
            {"entries": {}},
        ):
            with self.assertRaises(ValueError):
                reader.review(**(obj | bad))
        check = reader.review(**(obj | {"now_ms": obj["now_ms"] + 1001}))
        self.assertTrue(all(row["status"] == "stale" for row in check.values()))
        obj["entries"]["WX-2"]["guard"] = {"status": "cancelled"}
        self.assertEqual(reader.review(**obj)["WX-2"], {"status": "hold"})

    def test_hidden_or_undated_never_carry_over(self):
        obj = example()
        row = obj["products"].pop(0)
        self.assertEqual(reader.review(**obj)[row["sku"]], {"status": "unavailable"})
        obj["products"].append(row)
        row["extensions"] = {"other": {"end": 4102444800}}
        self.assertEqual(reader.review(**obj)[row["sku"]], {"status": "no_time"})
        row["is_password_protected"] = True
        self.assertEqual(reader.review(**obj)[row["sku"]], {"status": "unavailable"})

    def test_identity_and_fields(self):
        obj = example()
        for approved in (
            {"a": 0},
            {"0": 1},
            {"a": 1, "A": 2},
            {"a": True},
            {"x": 1, "y": 1},
            {"a&b": 1},
            {"x": 2**53},
            {},
        ):
            with self.assertRaises(ValueError):
                reader.path(approved)
        row = obj["products"][0]
        for change in (
            {"id": 999},
            {"sku": "other"},
            {"on_sale": False},
            {"extensions": {"offerwatch_notice": {"start": 1, "end": True}}},
            {"extensions": {"offerwatch_notice": {"start": 1, "end": 4102444801}}},
            {"extensions": {"offerwatch_notice": {"start": 2, "end": 2}}},
            {"extensions": {"offerwatch_notice": {"start": 0, "end": 2}}},
            {
                "extensions": {
                    "offerwatch_notice": {"start": 1, "end": 2, "url": "send"}
                }
            },
        ):
            with self.assertRaises(ValueError):
                reader.snapshot(obj["approved"], w.encode([row | change]).encode())

    def test_actual_six_sizes(self):
        doc = json.loads(replay.shop.FILE.read_bytes())
        for n in replay.shop.SIZES:
            approved = {s: doc["seed"]["ids"][s] for s in replay.shop.SKUS[:n]}
            items = reader.snapshot(approved, replay.shop.sample(n))
            self.assertEqual(list(items), sorted(approved))
            for s, item in items.items():
                self.assertEqual(item["status"], "timed")
                self.assertEqual(item["unit"], replay.shop.price(s))


class Signals(unittest.TestCase):
    def setUp(self):
        data = example()
        self.catalog = data["products"]
        self.identity = {"store": "shop", "series": "first"}
        self.args = self.identity | {
            "approved": data["approved"],
            "products": self.catalog,
        }
        self.host = self.identity | {
            "watch": data["approved"],
            "consent": True,
            "until_ms": 200000,
        }
        self.start = signals.publish(**self.args, at_ms=1000, prior=None)
        self.cursor = signals.plan(
            **self.host, now_ms=1000, last=None, message=self.start["public"]
        )["after_success"]

    def test_missed_price_stable_shortening_and_commit(self):
        row = self.catalog[0]
        row["extensions"]["offerwatch_notice"]["end"] -= 1
        second = signals.publish(**self.args, at_ms=2000, prior=self.start["state"])
        third = signals.publish(**self.args, at_ms=3000, prior=second["state"])
        msg = third["public"]
        self.assertEqual(msg["updates"], [[row["id"], 2]])
        self.assertFalse(
            any(
                k in w.encode(msg)
                for k in ("WX-", "total", "price", "watch", "until_ms")
            )
        )
        for _ in range(2):
            task = signals.plan(**self.host, now_ms=3001, last=self.cursor, message=msg)
            self.assertEqual(task["skus"], [row["sku"]])
        fourth = signals.publish(**self.args, at_ms=4000, prior=third["state"])
        empty = signals.plan(
            **self.host,
            now_ms=4001,
            last=task["after_success"],
            message=fourth["public"],
        )
        self.assertEqual(empty["skus"], [])
        self.assertIsNone(empty["path"])

    def test_id_retirement_for_out_of_stock(self):
        item = self.catalog[0]
        item["extensions"]["offerwatch_notice"]["end"] -= 1
        second = signals.publish(**self.args, at_ms=2000, prior=self.start["state"])
        item["is_in_stock"] = False
        third = signals.publish(**self.args, at_ms=3000, prior=second["state"])
        self.assertEqual(third["public"]["updates"], [])
        self.assertEqual(
            signals.plan(
                **self.host, now_ms=3000, last=self.cursor, message=third["public"]
            )["reason"],
            "gap",
        )

    def test_silence_out_of_order_and_invalid(self):
        msg = self.start["public"]
        for bad in (
            None,
            msg,
            msg | {"series": "other"},
            msg | {"store": "second"},
            msg | {"at_ms": 2001},
            msg | {"seq": True},
            msg | {"updates": [[1, 2], [1, 2]]},
        ):
            planned = signals.plan(
                **self.host, now_ms=2000, last=self.cursor, message=bad
            )
            self.assertEqual(planned["skus"], sorted(self.host["watch"]))
            self.assertIsNone(planned["after_success"])
        fresh = signals.publish(**self.args, at_ms=2000, prior=self.start["state"])[
            "public"
        ]
        self.assertEqual(
            signals.plan(**self.host, now_ms=7001, last=self.cursor, message=fresh)[
                "reason"
            ],
            "no_current_signal",
        )

    def test_watch_scope_expiry_and_periodic(self):
        fresh = signals.publish(**self.args, at_ms=61000, prior=self.start["state"])[
            "public"
        ]
        for bad in ({"consent": False}, {"until_ms": 61000}):
            with self.assertRaises(ValueError):
                signals.plan(
                    **(self.host | bad), now_ms=61000, last=self.cursor, message=fresh
                )
        task = signals.plan(**self.host, now_ms=61000, last=self.cursor, message=fresh)
        self.assertEqual(task["reason"], "periodic")
        private = copy.deepcopy(self.host)
        private["watch"].pop("WX-1")
        task = signals.plan(**private, now_ms=61000, last=self.cursor, message=fresh)
        self.assertEqual(task["reason"], "reset")
        self.assertNotIn("WX-1", task["path"])

    def test_keep_count_and_gaps(self):
        for keep in (1, 3, 12):
            current = self.start
            for i in range(1, keep + 2):
                current = signals.publish(
                    **self.args, at_ms=1000 + i, prior=current["state"], keep=keep
                )
                task = signals.plan(
                    **self.host,
                    now_ms=1000 + i,
                    last=self.cursor,
                    message=current["public"],
                )
                self.assertEqual(task["reason"], "changes" if i <= keep else "gap")

    def test_replay_bounds(self):
        report = replay.run()
        self.assertEqual(report["capacity"], [[25, 100, 100, 100]] * 3)
        for variants in report["traces"].values():
            for sample in variants.values():
                self.assertEqual(sample["all_patterns"]["after"], 0)
                self.assertEqual(sample["all_patterns"]["all_items"], 1331200)
        single = report["traces"]["1"]
        self.assertEqual(
            [v["all_patterns"]["items"] for v in single.values()],
            [621568, 146432, 24576],
        )
        dense = report["traces"]["100"]["12"]["all_arrive"]
        self.assertGreater(dense["gzip_bytes"], dense["all_bytes"])


class Standalone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.binary = kit.package()

    def call(self, verb, data=b"", code=0):
        raw = data if isinstance(data, bytes) else w.encode(data).encode()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / kit.NAME
            path.write_bytes(self.binary)
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(path), "notice", verb],
                cwd=tmp,
                input=raw,
                capture_output=True,
                timeout=7,
                check=False,
            )
            self.assertEqual([path], list(Path(tmp).iterdir()))
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(result.stderr, b"")
        return json.loads(result.stdout)

    def test_round_trip(self):
        with zipfile.ZipFile(io.BytesIO(self.binary)) as z:
            self.assertEqual(z.read(live.HELPER.name), live.HELPER.read_bytes())
        self.assertEqual(self.call("demo")["checks"], RESULTS)
        demo = self.call("example")
        self.assertEqual(self.call("review", demo), reader.review(**demo))
        obj = {"approved": demo["approved"]}
        self.assertIn("extensions.offerwatch_notice", self.call("path", obj)["path"])
        obj.update(products=demo["products"])
        self.assertEqual(len(self.call("inspect", obj)), 6)
        merchant = {"store": "shop", "series": "q1"}
        sent = self.call("publish", merchant | obj | {"at_ms": 1000, "prior": None})
        agent = merchant | {
            "watch": obj["approved"],
            "until_ms": 3000,
            "now_ms": 1500,
            "consent": True,
            "last": None,
            "message": sent["public"],
        }
        self.assertEqual(
            self.call("plan", agent)["skus"],
            sorted(merchant_key for merchant_key in obj["approved"]),
        )

    def test_malformed_cli(self):
        for raw in (
            b'{"approved":{"a":1,"a":2}}',
            b'{"approved":{"a":NaN}}',
            b'{"approved":{"x":true}}',
            b" " * 786433,
        ):
            self.assertEqual(self.call("path", raw, 2), {"status": "hold"})
