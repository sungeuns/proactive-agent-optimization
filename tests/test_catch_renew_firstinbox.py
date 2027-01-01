"""Independent database connections, races and boundary conditions for FirstInbox."""

import copy
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from optional import catch_renew_firstinbox as trial
from optional import catch_renew_firstinbox_terms as terms
from tools import offerwatch_renew_firstinbox as app

rules = terms.rules
T = 1900000000
NOW = (T + 2) * 1000


class Client(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "private.db"
        self.item = {"id": 17, "sku": "A-1", "enabled": True, "cap": 110000}
        self.watch = {"store": "test", "items": [self.item]}
        self.high = self.publish(0, 118000)
        self.low = self.publish(1, 105000)
        self.args = self.low, self.watch, self.db
        self.assertEqual(app.sync(self.high, self.watch, self.db, T * 1000), [])
        (self.job,) = app.sync(*self.args, NOW)
        self.quote = self.make(self.job)

    def publish(self, i, price, stock=True):
        folder = self.root / str(i)
        row = {
            "id": 17,
            "sku": "A-1",
            "price": price,
            "name": "상품",
            "start": T - 100,
            "stop": T + 200,
            "stock": stock,
        }
        app.pages.publish({"store": "test", "public": [row], "asof": T + i}, folder)
        return folder

    def make(self, job, fee=5000, at=NOW):
        return job | {
            "stock": True,
            "quantity": 1,
            "fee": fee,
            "currency": "KRW",
            "total": job["price"] + fee,
            "checked_ms": at,
        }

    def receipt(self, card):
        return {k: card[k] for k in ("store", "sku", "request", "card")}

    def test_recovery_and_old_receipt(self):
        first = app.review(*self.args, self.quote, NOW)
        (job,) = app.sync(*self.args, NOW + 1)
        self.assertNotEqual(job["request"], self.job["request"])
        with self.assertRaises(ValueError):
            app.review(*self.args, self.quote, NOW + 1)
        second = app.review(*self.args, self.make(job, 3000, NOW + 1), NOW + 1)
        self.assertEqual(second["card"], first["card"])
        self.assertEqual(second["total"], 108000)
        with self.assertRaises(ValueError):
            app.shown(*self.args, self.receipt(first), NOW + 1)
        app.shown(*self.args, self.receipt(second), NOW + 1)
        self.assertEqual(app.sync(*self.args, NOW + 2), [])

    def test_over_and_return(self):
        self.assertEqual(
            app.review(*self.args, self.make(self.job, 5001), NOW), {"action": "over"}
        )
        with self.assertRaises(ValueError):
            app.review(*self.args, self.quote, NOW)
        (job,) = app.sync(*self.args, NOW)
        self.assertEqual(
            app.review(*self.args, self.make(job, 0), NOW)["total"], 105000
        )

    def test_version_rewind(self):
        with self.assertRaises(ValueError):
            app.sync(self.high, self.watch, self.db, NOW)
        with self.assertRaises(ValueError):
            app.review(self.high, self.watch, self.db, self.quote, NOW)

    def test_disabled_offline_must_rearm(self):
        first = app.review(*self.args, self.quote, NOW)
        self.item["enabled"] = False
        self.assertEqual(app.sync(self.root / "missing", self.watch, self.db, NOW), [])
        self.item["enabled"] = True
        with self.assertRaises(ValueError):
            app.shown(*self.args, self.receipt(first), NOW)
        self.assertEqual(app.sync(*self.args, NOW), [])

    def test_new_cycle(self):
        first = app.review(*self.args, self.quote, NOW)
        high = self.publish(3, 120000)
        low = self.publish(4, 105000)
        self.assertFalse(app.sync(high, self.watch, self.db, NOW + 1000))
        (job,) = app.sync(low, self.watch, self.db, NOW + 2000)
        second = app.review(
            low, self.watch, self.db, self.make(job, at=NOW + 2000), NOW + 2000
        )
        self.assertNotEqual(first["card"], second["card"])

    def test_hold_on_change(self):
        first = app.review(*self.args, self.quote, NOW)
        self.item["cap"] -= 1
        with self.assertRaises(ValueError):
            app.shown(*self.args, self.receipt(first), NOW)
        self.assertFalse(app.sync(*self.args, NOW))

    def test_expiry_receipt(self):
        (job,) = app.sync(*self.args, NOW + 197999)
        card = app.review(*self.args, self.make(job, at=NOW + 197999), NOW + 197999)
        self.assertEqual(card["until_ms"], NOW + 198000)
        with self.assertRaises(ValueError):
            app.shown(*self.args, self.receipt(card), NOW + 198000)
        self.assertFalse(app.sync(*self.args, NOW + 198001))

    def test_clock_edges(self):
        for tick in (NOW - 1, NOW + 30000):
            self.assertRaises(ValueError, app.review, *self.args, self.quote, tick)
        card = app.review(*self.args, self.quote, NOW + 29999)
        for tick in (NOW + 29998, NOW + 30000):
            self.assertRaises(
                ValueError, app.shown, *self.args, self.receipt(card), tick
            )

    def test_untrusted_values(self):
        for field, bad in {
            "id": True,
            "checked_ms": NOW - 1,
            "stock": 1,
            "price": 105001,
            "fee": -1,
            "store": "other",
            "currency": "USD",
            "total": True,
            "quantity": True,
            "request": None,
            "stop": T + 201,
            "extra": 1,
        }.items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                app.review(*self.args, self.quote | {field: bad}, NOW)
        self.assertEqual(app.review(*self.args, self.quote, NOW)["action"], "replace")

    def test_racing_retries(self):
        def contest(fn, payload):
            start = Barrier(8)

            def worker(i):
                start.wait(timeout=10)
                try:
                    return fn(*self.args, payload, NOW)
                except ValueError:
                    return None

            with ThreadPoolExecutor(max_workers=8) as pool:
                return [v for v in pool.map(worker, range(8)) if v]

        (card,) = contest(app.review, self.quote)
        self.assertEqual(
            contest(app.shown, self.receipt(card)), [{"action": "recorded"}]
        )
        self.assertFalse(app.sync(*self.args, NOW))

    def test_rollback(self):
        with app.write(self.db) as c:
            c.execute(
                "CREATE TRIGGER stop BEFORE UPDATE ON slot BEGIN SELECT RAISE(ABORT,'hold'); END"
            )
        self.assertRaises(sqlite3.Error, app.review, *self.args, self.quote, NOW)
        with app.write(self.db) as c:
            c.execute("DROP TRIGGER stop")
        self.assertEqual(app.review(*self.args, self.quote, NOW)["action"], "replace")


class Recorded(unittest.TestCase):
    def test_measured(self):
        result = trial.check()
        self.assertEqual(
            [result["totals"][m]["displays"] for m in ("grid", "inbox")], [8, 14]
        )
        self.assertEqual(result["totals"]["inbox"]["redraws"], 2)

    def test_browser_tamper(self):
        shop = json.loads(trial.RAW.read_bytes())["stores"][0]
        for attr, value in (
            ("nodes", 2),
            ("shown", 0),
            ("text", "wrong"),
            ("reused", True),
        ):
            case = copy.deepcopy(shop["trials"][0])
            case["rounds"][0]["inbox"]["display"][attr] = value
            self.assertRaises(ValueError, trial.validate, case, shop["ids"])

    def test_replay(self):
        rows = terms.check()["budgets"]
        self.assertEqual(rows["6"]["json"]["correct"], 22)
        self.assertEqual(rows["9"]["html"]["correct"], 28)
        self.assertEqual(rows["24"]["lag"]["correct"], 2)

    def test_terms(self):
        self.assertEqual(rules.demo(), {"html": [[], [0]], "json": [[], [0]]})
        for kind, doc in (
            ("json", '{"coupon":2,"coupon":2,"through":9,"freeFrom":1,"delivery":0}'),
            ("html", "무료"),
            ("json", '{"coupon":true,"through":9,"freeFrom":1,"delivery":0}'),
        ):
            self.assertRaises(ValueError, rules.read, doc, kind)
