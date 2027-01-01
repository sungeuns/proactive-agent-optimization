"""No requests to live stores. Exercise both the agent and the archived screen grading."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from optional import sprint_check, sprint_live
from tests.test_bell_consumer import POLICY, START, event
from tests.test_unsignalled_live import ADDRESS, MONEY, quote
from tools import sprint as s
from tools import sprint_kit as kit

P = POLICY | {"shipping": 2500}
c = s.c


def body(fee=0, freight=2500):
    d = quote(freight, fee)
    d["items"][0].update(
        item_data=[],
        show_backorder_badge=False,
        low_stock_remaining=None,
        quantity_limits={"minimum": 1, "maximum": 3, "multiple_of": 1},
    )
    d["fees"] = (
        [{"totals": MONEY | {"total": str(fee), "total_tax": "0"}}] if fee else []
    )
    d["billing_address"] = ADDRESS.copy()
    return d


class Sprint(unittest.TestCase):
    def setUp(self):
        self.at = START
        self.enterContext(patch.object(c, "millis", lambda: self.at))
        self.state = s.start(P, True, START)
        self.fetch = Mock(traffic=[])
        self.raw = c.compact(body(2200))
        self.fetch.side_effect = self.serve
        self.read = self.enterContext(
            patch.object(
                s, "again", side_effect=lambda client, key: (self.raw, "renewed")
            )
        )
        self.key = None

    def serve(self, path, prev, payload):
        if path.endswith("add-item"):
            return self.raw, "first"
        address = ADDRESS if prev else {"country": "KR", "postcode": ""}
        return c.compact(
            {
                "billing_address": address,
                "shipping_address": address,
                "errors": [],
                "coupons": [],
                "items": [],
            }
        ), "setup"

    def tick(self, msg=None):
        r, self.key = s.tick(self.state, P, msg, self.key, self.fetch, lambda: None)
        self.assertNotIn("renewed", str(r))
        return r

    def test_budget_renewal_two_crossings_and_spend(self):
        self.assertFalse(self.tick()["alerts"])
        self.assertEqual(self.key, "first")
        for i, fee in enumerate([3300, 0, 2200, 0, 2200], 1):
            self.raw = c.compact(body(fee))
            self.at += 2200
            r = self.tick(event(self.at, total=100000 + fee))
            self.assertEqual(
                r["state"], "skip" if i == 1 else "done" if i == 5 else "checked"
            )
            self.assertEqual(
                [v["number"] for v in r["alerts"]], [i // 2] if i in (2, 4) else []
            )
        self.assertEqual(self.fetch.call_count, 3)
        self.assertEqual(
            [a.args[1] for a in self.read.call_args_list],
            ["first", "renewed", "renewed"],
        )
        self.assertIsNone(self.key)

    def test_old_duplicate_early_expired_lease_and_seller_inputs(self):
        self.tick()
        self.raw = c.compact(body())
        first = event(self.at, total=100000)
        self.assertEqual(self.tick(first)["state"], "wait")
        self.at += 2200
        for changes in (
            {"origin": "https://else.invalid"},
            {"token": "external"},
            {"product": [11, "OTHER"]},
            {"ready": self.at + 1},
        ):
            with self.assertRaises(ValueError):
                self.tick(first | changes)
        with self.assertRaises(ValueError):
            self.tick(event(self.at))
        self.assertEqual(self.tick(first | {"expires": self.at})["state"], "old")
        self.assertEqual(self.tick(first)["state"], "checked")
        self.assertEqual(self.tick(first)["state"], "old")
        self.at = START + s.SPAN
        with self.assertRaises(ValueError):
            self.tick(event(self.at, total=102200))
        self.assertEqual(self.read.call_count, 1)

    def test_mismatch_does_not_change_side(self):
        self.tick()
        self.at += 2000
        self.raw = c.compact(body(freight=4000))
        with self.assertRaises(ValueError):
            self.tick(event(self.at, total=100000))
        self.raw = c.compact(body())
        self.at += 2000
        with self.assertRaises(ValueError):
            self.tick(event(self.at, total=99999))
        self.assertEqual(self.state["history"]["11"], [False, 0, START])

    def test_revocation_between_requests(self):
        active = Mock(side_effect=[None, ValueError])
        with self.assertRaises(ValueError):
            s.tick(self.state, P, None, None, self.fetch, active)
        self.assertEqual(self.fetch.call_count, 1)

    def test_unsuitable_or_personalized_bodies(self):
        for path, bad in [
            (["items", 0, "quantity_limits", "maximum"], 0),
            (["items", 0, "quantity_limits", "minimum"], True),
            (["items", 0, "is_in_stock"], False),
            (["items", 0, "is_purchasable"], False),
            (["items", 0, "low_stock_remaining"], 0),
            (["items", 0, "backorders_allowed"], True),
            (["items", 0, "show_backorder_badge"], True),
            (["items", 0, "item_data"], ["custom"]),
            (["fees", 0, "totals", "total"], "0"),
            (["fees", 0, "totals", "currency_minor_unit"], False),
            (["fees", 0, "totals", "total_tax"], "10"),
            (["coupons"], ["other"]),
            (["errors"], ["stock"]),
            (["billing_address", "email"], "private"),
            (["billing_address", "postcode"], "12345"),
            (["shipping_address", "address_1"], "a"),
            (["shipping_rates", 0, "destination", "city"], "city"),
        ]:
            d = body(2200)
            parent = d
            for k in path[:-1]:
                parent = parent[k]
            parent[path[-1]] = bad
            with self.subTest(path=path), self.assertRaises(ValueError):
                s.inspect_cart(c.compact(d), P)

    def test_events_and_idle_end(self):
        r, w = os.pipe()
        try:
            reader = s.events(r, lambda: 3000)
            os.write(w, b'{}\n{}\n{"x":2,"x":2}\n')
            self.assertEqual(next(reader), {})
            self.assertEqual(next(reader), {})
            with self.assertRaises(ValueError):
                next(reader)
            self.assertEqual(list(s.events(r, lambda: 0)), [])
        finally:
            os.close(r)
            os.close(w)

    def test_isolated_package_demo_and_consent(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / kit.ZIP.name
            file.write_bytes(kit.package())
            cmd = [sys.executable, "-I", "-B", file]
            self.assertEqual(
                json.loads(subprocess.check_output([*cmd, "demo"]))["reuse_requests"], 6
            )
            for opts in (
                [],
                ["--guest-cart"],
                ["--reuse"],
                ["--fresh", "--reuse", "--guest-cart"],
            ):
                r = subprocess.run(
                    [*cmd, "watch", tmp, *opts], capture_output=True, check=False
                )
                self.assertEqual(r.returncode, 2)
            self.assertNotIn(b"renewed", r.stderr)

    def test_approval_is_single_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp).resolve() / "watch.json"
            dest.write_bytes(c.compact(P))
            dest.chmod(0o600)
            a = SimpleNamespace(folder=dest.parent, twice=False, reuse=True, lab=None)
            with (
                patch.object(sys, "stdin", SimpleNamespace(fileno=lambda: 0)),
                patch.object(sys, "stdout", io.StringIO()) as out,
                patch.object(s, "events", return_value=iter([])),
                patch.object(c, "HTTPS", return_value=self.fetch),
            ):
                s.watch(a)
                self.assertEqual(
                    json.loads(out.getvalue()), {"state": "checked", "alerts": []}
                )
                with self.assertRaises(FileExistsError):
                    s.watch(a)
            self.assertEqual((dest.parent / "used").read_bytes(), b"")
            self.assertEqual(self.fetch.call_count, 3)


class Confirmation(unittest.TestCase):
    def test_receipt_must_match_this_request(self):
        client = SimpleNamespace(
            host="offerwatch.invalid", traffic=[], lab=None, ssl=None
        )
        for challenge, age, ok in (
            ("wrong", "0", False),
            (None, "0", False),
            ("1" * 32, "2", False),
            ("1" * 32, "0", True),
        ):
            h = Message()
            h["Content-Type"] = "application/json"
            h["Age"] = age
            h["Cart-Token"] = "other"
            if challenge:
                h["X-OfferWatch-Rates"] = challenge
            with (
                patch.object(s.http.client, "HTTPSConnection") as ctor,
                patch.object(s.secrets, "token_hex", return_value="1" * 32),
            ):
                conn = ctor.return_value
                res = conn.getresponse.return_value.__enter__.return_value
                res.status = 200
                res.headers = h
                res.getheader = h.get
                res.read.return_value = b"{}"
                if ok:
                    self.assertEqual(s.again(client, "local"), (b"{}", "other"))
                else:
                    with self.assertRaises(ValueError):
                        s.again(client, "local")
                call = conn.request.call_args
                self.assertEqual(call.args, ("GET", s.CART))
                self.assertNotIn("Cookie", call.kwargs["headers"])
                conn.close.assert_called_once()

    def test_invalid_token_never_sent(self):
        for value in (None, "", "a\r\nb", "a" * 4097):
            with self.assertRaises(ValueError):
                s.again(None, value)


class Evidence(unittest.TestCase):
    def test_arrival_and_persistence_are_separate(self):
        data = json.loads(sprint_live.path(False).read_bytes())
        rows = sprint_check.verify(data)["groups"]
        self.assertEqual(
            (rows["fresh5"]["hits"], rows["fresh5"]["after_applied"]), (4, 2)
        )
        self.assertEqual(
            (rows["reuse5"]["hits"], rows["reuse5"]["after_applied"]), (4, 0)
        )
        arm = "fresh5_one"
        index = sprint_live.ARMS.index(arm)
        data["screens"][index] = data["screens"][sprint_live.ARMS.index("fresh5_three")]
        with self.assertRaises(ValueError):
            sprint_check.verify(data)

    def test_guarded_deal_and_stale_controls(self):
        from optional import sprint_guard as g

        row = json.loads(g.OUT.read_bytes())
        self.assertEqual(g.verify(row)["actual"][-1], 101500)
        row["reads"][2]["echo"] = False
        with self.assertRaises(ValueError):
            g.verify(row)

    def test_verified_runs(self):
        for i in (0, 1):
            data = json.loads(sprint_live.path(i).read_bytes())
            rows = sprint_check.verify(data, i)["groups"]
            for g, d in rows.items():
                self.assertEqual(d["requests"], 15 if g.startswith("reuse") else 27)
                self.assertEqual(d["checked"], 9)
                self.assertEqual(d["members"]["three"]["hits"], 0)
            one = data["lanes"]["reuse_one"][2]["reply"]
            one["traffic"] *= 3
            with self.assertRaises(ValueError):
                sprint_check.verify(data, i)
