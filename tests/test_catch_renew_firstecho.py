"""Public revalidation, process interruptions and private cart eligibility."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_firstecho as study
from optional import catch_renew_firstecho_share as group
from tools import offerwatch_renew_firstecho_share as sharing
from tools import offerwatch_renew_firstecho_trial as trial

echo, public = trial.echo, trial.public


class Watch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "one.db"
        self.doc = trial.example()
        self.first = self.take(1)
        self.current = self.take(3)
        self.time = self.doc["rows"][2][1] * 1000
        self.w = {
            "shop": "trial",
            "sku": "INBOX-0",
            "enabled": True,
            "limit": 100000,
            "until": self.doc["rows"][-1][4],
        }
        self.cmd = {
            "op": "register",
            "watch": self.w,
            "mode": "json",
            "cart": trial.quote(self.first),
        }
        self.start()
        self.receipts = {}
        self.log = []
        self.match = []

    def take(self, n):
        return self.doc | {"rows": self.doc["rows"][:n]}

    def start(self):
        echo.run(self.db, self.cmd, timer=lambda: self.doc["rows"][0][1] * 1000)

    def tick(self, ask=None):
        return echo.run(self.db, {"op": "tick"}, ask or self.ask, lambda: self.time)

    def ask(self, k, p):
        self.log.append(k)
        if k == "lookup":
            return self.receipts.get(p["ticket"])
        if k == "show":
            self.assertNotIn(p["ticket"], self.receipts)
            ack = {x: p[x] for x in ("seq", "ticket", "total")}
            ack["shown_ms"] = self.time
            self.receipts[ack["ticket"]] = ack
            return ack
        if k == "cart":
            self.assertEqual(p, {"headers": {}})
            return trial.quote(self.current) | {"checked_ms": self.time}
        self.assertEqual(k, "public")
        self.match.append(p["match"])
        return public.response(
            public.signal.publish(self.current), p["style"], p["match"]
        )

    def test_no_cart_until_observed(self):
        self.current = self.take(2)
        self.time -= 1
        self.assertEqual(self.tick()["action"], "quiet")
        self.time += 1
        self.assertEqual(self.log, ["public"])
        self.current = self.take(3)
        self.assertEqual(self.tick()["action"], "done")
        self.assertEqual(self.tick()["action"], "inactive")
        self.assertEqual(len(self.receipts), 1)

    def test_retry_without_new_price(self):
        def fail(op, params):
            return None if op == "cart" else self.ask(op, params)

        with self.assertRaises((ValueError, TypeError)):
            self.tick(fail)
        self.assertEqual(self.tick()["action"], "done")
        self.assertIsNone(self.match[0])
        self.assertIsNotNone(self.match[1])

    def test_ending_before_ack(self):
        def cut(k, p):
            answer = self.ask(k, p)
            if k == "show":
                raise BrokenPipeError
            return answer

        with self.assertRaises(BrokenPipeError):
            self.tick(cut)
        self.time = self.w["until"] * 1000 + 99
        self.assertEqual(self.tick()["action"], "done")
        self.assertEqual(self.log, ["public", "cart", "show", "lookup"])
        self.assertEqual(self.tick()["action"], "inactive")

    def test_invalid_receipt(self):
        def other(k, p):
            result = self.ask(k, p)
            return result | {"ticket": "other"} if k == "show" else result

        with self.assertRaises(ValueError):
            self.tick(other)
        key = next(iter(self.receipts))
        self.receipts[key]["shown_ms"] = self.time + 2500
        self.time += 2600
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(self.log.count("show"), 1)

    def test_cancel_during_cart(self):
        def revoke(k, p):
            if k == "cart":
                echo.run(self.db, {"op": "cancel"})
            return self.ask(k, p)

        with self.assertRaises(ValueError):
            self.tick(revoke)
        self.assertNotIn("show", self.log)
        self.assertEqual(self.tick()["action"], "inactive")

    def test_order_and_terms(self):
        for patch in (
            {"price": 3000},
            {"errors": ["out"]},
            {"quantity": True},
            {"checked_ms": self.time - 2500},
            {"sku": "other"},
            {"stock": False},
        ):

            def changed(k, p, patch=patch):
                ans = self.ask(k, p)
                return ans | patch if k == "cart" else ans

            with self.assertRaises(ValueError):
                self.tick(changed)
        self.current = self.take(2)
        with self.assertRaises(ValueError):
            self.tick()
        self.assertNotIn("show", self.log)

    def test_expiration(self):
        self.time = self.current["rows"][-1][-1] * 1000
        self.assertEqual(self.tick()["action"], "expired")
        self.assertEqual(self.log, ["public"])
        self.time = self.w["until"] * 1000
        self.assertEqual(self.tick()["action"], "inactive")

    def test_changes_and_304(self):
        hint = public.signal.publish(self.current)
        for style in ("price", "json", "html"):
            result = public.response(hint, style)
            empty = public.response(hint, style, result["etag"])
            self.assertEqual(empty["status"], 304)
            self.assertEqual(
                public.checked(result, style, None),
                public.checked(empty, style, result),
            )
            for invalid in (
                empty | {"body": "!"},
                empty | {"etag": "*"},
                result | {"media": "unknown"},
                result | {"body": result["body"] + "!"},
            ):
                with self.assertRaises(ValueError):
                    public.checked(invalid, style, result)
            with self.assertRaises(ValueError):
                public.checked(empty, style, None)

    def test_no_extra_fields(self):
        hint = public.signal.publish(self.current)
        for patch in (
            {"limit": 1},
            {"sku": "other"},
            {"currency": "USD"},
            {"ends": [[1, 200000]]},
        ):
            with self.assertRaises(ValueError):
                public.parse(json.dumps(hint | patch), "json")
        with self.assertRaises(ValueError):
            public.parse('{"sku":"X",' + json.dumps(hint)[1:], "json")
        with self.assertRaises(ValueError):
            public.parse(public.text(hint, "html") + "<iframe>", "html")

    def test_shared_scope(self):
        def read(style, match):
            return public.response(public.signal.publish(self.current), style, match)

        stream = sharing.Resource(read)
        first = stream.refresh()
        old = first("json")
        second = stream.refresh()
        self.assertEqual(second("json")["status"], 200)
        self.assertEqual(second("json", old["etag"])["status"], 304)
        with self.assertRaises(ValueError):
            second("html")
        with self.assertRaises(ValueError):
            first("json")
        self.current = self.take(2)
        with self.assertRaises(ValueError):
            stream.refresh()
        with self.assertRaises(ValueError):
            second("json")

    def test_price_replay(self):
        one = trial.compare(self.doc, 1, 100000, 3, [3])["modes"]
        self.assertEqual(one["json"]["outcome"], "first")
        self.assertEqual(one["html"]["shownSeq"], 4)
        self.assertEqual(one["event"]["outcome"], "later")
        self.assertEqual(one["price"]["shownSeq"], 7)
        two = trial.compare(self.doc, 1, 100000, 3, [3], [4, 5])["modes"]
        self.assertEqual(two["json"]["outcome"], "later")
        for missed in ([2], [22], [0]):
            with self.assertRaises(ValueError):
                trial.compare(self.doc, 1, 100000, 3, missed)

    def test_bad_capture(self):
        shop = copy.deepcopy(study.frozen()["stores"][0])
        row = next(r for r in shop["runs"] if r["case"] == "lostAck")
        row["retry"]["json"]["calls"][0]["found"]["total"] += 1
        with self.assertRaises(ValueError):
            study.audit(shop, "UTC")

    def test_shared_counts(self):
        data = group.frozen()
        data["results"][0]["points"][0]["bytes"] -= 1
        with self.assertRaises(ValueError):
            group.summarize(data)
