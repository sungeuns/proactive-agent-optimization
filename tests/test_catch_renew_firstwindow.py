"""Safety checks for last-confirmed windows, wake messages and offline imports."""

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_firstwindow as study
from optional import catch_renew_firstwindow_signal as field
from tools import offerwatch_renew_firstwindow_csv as csv
from tools import offerwatch_renew_firstwindow_drop as drop
from tools import offerwatch_renew_firstwindow_replay as examples

signal = field.signal
app = study.app


class Window(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "watch.db"
        self.doc = app.sample()
        self.s = self.doc["rows"][1]
        self.t = self.doc["rows"][-1][1] * 1000
        self.first = examples.cart(self.doc | {"rows": self.doc["rows"][:2]})
        self.quote = examples.cart(self.doc, 2)
        self.watch = {
            "shop": "trial",
            "sku": "INBOX-0",
            "limit": 100000,
            "until": self.doc["rows"][-1][4],
            "enabled": True,
        }
        app.transact(
            self.db,
            "register",
            {"watch": self.watch, "cart": self.first},
            self.s[1] * 1000,
        )

    def test_window(self):
        self.assertTrue(app.demo()["eligible"])
        self.assertEqual(app.summarize(self.doc, 3)["peak"], [21, 100000])
        self.assertEqual(app.summarize(self.doc, 21)["peak"], [])
        self.assertFalse(
            app.eligible(self.doc["rows"][-1], app.summarize(self.doc, 21), 100000)
        )
        with self.assertRaises(ValueError):
            app.summarize(self.doc, 22)
        with self.assertRaises(ValueError):
            app.summarize(self.doc | {"rows": self.doc["rows"][4:]}, 2)
        with self.assertRaises(ValueError):
            app.summarize(self.doc | {"rows": [self.s, self.s]}, 2)

    def test_recent_tie(self):
        self.doc["rows"][12][3] = 5001
        self.assertEqual(app.summarize(self.doc, 2)["peak"], [13, 100001])
        self.assertFalse(app.eligible(self.s, app.summarize(self.doc, 2), 100001))
        self.assertFalse(app.eligible(self.s, app.summarize(self.doc, 2), 99999))

    def test_no_malformed_evidence(self):
        reply = app.summarize(self.doc, 2)
        for patch in (
            {"peak": [2, 100001]},
            {"peak": []},
            {"peak": [4, 99999]},
            {"peak": [21, 100001]},
            {"peak": [20, 100000]},
            {"after": True},
            {"currency": "JPY"},
            {"secret": 1},
            {"after": 1},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                app.eligible(self.s, reply | patch, 100000)

    def test_cart_and_age(self):
        for patch in (
            {"price": 94999},
            {"quantity": True},
            {"stock": 1},
            {"errors": ["cart"]},
            {"shop": "B"},
            {"sku": "X"},
            {"total": 100001},
            {"checked_ms": self.t + 1},
            {"currency": "USD"},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                app.review(self.watch, self.s, self.quote | patch, self.t)
        for end in (self.t + 2500, self.watch["until"] * 1000):
            with self.assertRaises(ValueError):
                app.review(self.watch, self.s, self.quote, end)
        for patch in ({"enabled": 0}, {"until": self.t // 1000}):
            with self.assertRaises(ValueError):
                app.review(self.watch | patch, self.s, self.quote, self.t)

    def test_only_a_receipt_advances(self):
        run = lambda op, data, elapsed: app.transact(
            self.db, op, data, self.t + elapsed
        )
        check = run("resume", {"cart": self.quote}, 1)
        self.assertEqual(check["action"], "candidate")
        self.assertEqual(run("next", {}, 2)["headers"], {app.HEADER: "2"})
        for n, at in ((21, 0), (22, 3), (21, 100), (21, 2500)):
            with self.assertRaises(ValueError):
                run(
                    "shown",
                    {"seq": n, "shown_ms": self.t + at},
                    max(4, at - 1) if at != 2500 else 2501,
                )
        run("shown", {"seq": 21, "shown_ms": self.t + 20}, 25)
        self.assertEqual(run("next", {}, 26)["headers"], {app.HEADER: "21"})
        with self.assertRaises(ValueError):
            run("resume", {"cart": self.quote}, 27)
        run("cancel", {}, 28)
        self.assertEqual(run("next", {}, 29), {"action": "inactive"})

    def test_hold_before_permission(self):
        self.doc["rows"][-1][2] = 90000
        data = {"hint": signal.publish(self.doc)}
        self.assertEqual(
            signal.receive(self.db, data, self.t), {"action": "ask_permission"}
        )
        self.assertEqual(
            signal.receive(self.db, data, self.t, True)["headers"], {app.HEADER: "2"}
        )
        with self.assertRaises(ValueError):
            signal.receive(
                self.db, data | {"cart": examples.cart(self.doc, 2)}, self.t, False
            )
        self.assertEqual(
            signal.receive(
                self.db, data | {"cart": examples.cart(self.doc, 2)}, self.t, True
            )["action"],
            "candidate",
        )

    def test_pending_and_cancel(self):
        hint = signal.publish(self.doc)
        data = {"hint": hint, "cart": examples.cart(self.doc)}
        self.assertEqual(signal.receive(self.db, data, self.t)["action"], "candidate")
        stale = self.doc | {"rows": self.doc["rows"][:-1]}
        with self.assertRaises(ValueError):
            signal.receive(self.db, {"hint": signal.publish(stale)}, self.t)
        app.transact(self.db, "cancel", {}, self.t)
        self.assertEqual(signal.receive(self.db, data, self.t), {"action": "inactive"})
        with self.assertRaises(sqlite3.Error):
            signal.receive(self.temp.name, data, self.t)

    def test_drop(self):
        fall = self.doc | {"rows": self.doc["rows"][2:4]}
        event = drop.publish(fall)
        self.assertEqual(event["totals"], [100001, 99999])
        request = {"note": event}
        self.assertEqual(
            drop.review(self.db, request, self.t), {"action": "check", "headers": {}}
        )
        data = request | {"cart": examples.cart(fall) | {"checked_ms": self.t}}
        with self.assertRaises(ValueError):
            drop.review(self.db, request | {"cart": examples.cart(self.doc)}, self.t)
        self.assertEqual(drop.review(self.db, data, self.t)["action"], "candidate")
        with self.assertRaises(ValueError):
            drop.review(self.db, data, event["until"] * 1000)
        self.assertIsNone(drop.publish(self.doc | {"rows": self.doc["rows"][1:3]}))
        self.assertEqual(
            drop.review(self.db, {"note": event | {"totals": [100000, 99999]}}, self.t)[
                "action"
            ],
            "quiet",
        )
        with self.assertRaises(ValueError):
            drop.validate(event | {"budget": 100000})

    def test_receipt_collision(self):
        cases = examples.demo()
        self.assertIn("recorded", cases["hidden"])
        self.assertNotIn("candidate", cases["twin"])
        for k in ("hidden", "twin"):
            self.assertIn("ask_permission", cases[k])

    def test_import(self):
        blob = csv.export(self.doc)
        self.assertEqual(csv.read(blob), self.doc)
        self.assertEqual(csv.read(b"\xef\xbb\xbf" + blob), self.doc)
        out = csv.audit(self.doc, 2, 100000)
        self.assertTrue(out["window"])
        self.assertFalse(out["currentOnly"])
        for bad in (
            blob.replace(b"seq", b"email"),
            blob.replace(b"95000", b"=95000"),
            blob.replace(b"95000", b"+95000"),
            blob.replace(b"95000", b"095000"),
            blob + b"\n",
            blob * 3000,
        ):
            with self.assertRaises(ValueError):
                csv.read(bad)
        for value in (0, -1, 21, True):
            with self.assertRaises(ValueError):
                csv.audit(self.doc, value, 100000)
        self.assertNotIn("limit", json.dumps(signal.publish(self.doc)))

    def test_corrupt_card(self):
        shop = study.frozen()["stores"][0]
        r = next(x for x in shop["runs"] if "ack" in x)
        r["decisions"]["json"]["screen"]["text"] = "wrong"
        with self.assertRaises(ValueError):
            study.audit(shop, "UTC")

    def test_corrupt_optional_check(self):
        shop = copy.deepcopy(field.frozen()["stores"][1])
        r = next(x for x in shop["runs"] if "consent" in x)
        r["default"]["value"] = {"action": "check", "headers": {app.HEADER: "1"}}
        with self.assertRaises(ValueError):
            field.audit(shop, "Asia/Seoul")
