"""Isolated Evening watch and ZIP CLI. Only local synthetic schedules and guest carts."""

import base64
import hmac
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from tests.test_sprint import ADDRESS, MONEY, body
from tools import evening as e
from tools import evening_kit as kit
from tools.agenda_demo import BASE
from tools.evening_demo import demo

T = 1000 * BASE
SALE = "df07be39-1079-48d1-b21b-1c9eb56e8f54"
OTHER = "bf07be39-1079-48d1-b21b-1c9eb56e8f54"
SECRET = "ab" * 32


def grant(at=BASE):
    return {
        "origin": e.c.LAB,
        "item": [11, "LEAD-B", 100000],
        "shipping": 2500,
        "earliest": at + 7,
        "prefer": at + 14,
        "lead": 8,
        "until": at + 120,
    }


def sale(**changes):
    return {
        "product": 11,
        "sku": "LEAD-B",
        "start": BASE + 2,
        "instance": SALE,
        "previous": 0,
        "end": BASE + 24,
        "read": BASE + 2,
    } | changes


def sign(raw, key=SECRET):
    return base64.b64encode(hmac.digest(key.encode(), raw, "sha256")).decode()


def packet(**changes):
    raw = e.c.compact({"action": e.ACTION, "arg": sale(**changes)})
    return {"body": raw.decode(), "signature": sign(raw)}


class Watch(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.tmp / "watch"
        self.key = self.tmp / "key"
        self.key.touch(mode=0o600)
        self.key.write_bytes(e.c.compact({"origin": e.c.LAB, "secret": SECRET}))
        self.now = T
        self.enterContext(patch.object(e.c, "millis", lambda: self.now))
        self.p = grant()
        self.proof = {"instance": SALE, "start": BASE + 2, "end": BASE + 24}
        self.cart = self.enterContext(patch.object(e, "cart", side_effect=self.quote))
        self.factory = Mock(return_value=Mock(traffic=[]))

    def quote(self, fetch, p, active):
        active()
        return [97500, 2500, 0, 100000], self.proof.copy()

    def send(self, **edits):
        data = packet(**edits)
        return e.receive(self.home, self.key, data["body"].encode(), data["signature"])

    def schedule(self, end=24, **opts):
        e.begin(self.home, self.p, self.key, **opts)
        self.now = T + 2000
        self.assertEqual(self.send(end=BASE + end)["state"], "scheduled")
        return e.pending(self.home)

    def tick(self, delta):
        self.now = T + delta
        return e.tick(self.home, self.factory)

    def test_cart_deadline_reanchors_following_shortening(self):
        self.schedule()
        self.proof["end"] = BASE + 36
        alert = self.tick(14000)["alerts"][0]
        self.assertEqual(alert["expires"], T + 35000)
        self.assertEqual(e.state(self.home)["event"]["end"], BASE + 36)
        self.now += 1000
        r = self.send(previous=BASE + 36, read=BASE + 15, end=BASE + 20)
        self.assertEqual((r["state"], r["hide"]), ("retired", [1]))
        self.assertEqual(e.state(self.home)["event"]["end"], BASE + 20)

    def test_shortening_signed_during_cart_can_close_after_second_boundary(self):
        def delayed(fetch, p, active):
            values = self.quote(fetch, p, active)
            self.now += 450
            return values

        self.schedule()
        self.cart.side_effect = delayed
        self.assertTrue(self.tick(14800)["alerts"])
        self.assertEqual(self.now, T + 15250)
        for read, end in ((13, 18), (14, 30)):
            self.assertEqual(
                self.send(previous=BASE + 24, read=BASE + read, end=BASE + end)["hide"],
                [],
            )
        self.assertEqual(
            self.send(previous=BASE + 24, read=BASE + 14, end=BASE + 18)["hide"], [1]
        )

    def test_grant_must_be_private_finite_explicit_and_future(self):
        for fields in (
            {"item": [11, "LEAD-B", False]},
            {"shipping": False},
            {"shipping": -1},
            {"prefer": BASE, "earliest": BASE},
            {"earliest": BASE + 15},
            {"until": BASE + 21},
            {"lead": 5},
            {"lead": 6.0},
            {"lead": 604801, "until": BASE + 700000},
            {"until": BASE + 30 * 86400 + 1},
            {"allow_early": True},
            {"origin": "http://offerwatch.invalid"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                e.begin(self.home, self.p | fields, self.key)
        for opts in ({"early": 1}, {"retry": True}, {"early": True, "retry": 1}):
            with self.assertRaises(ValueError):
                e.begin(self.home, self.p, self.key, **opts)
        self.assertFalse(self.home.exists())
        e.validate(self.p | {"lead": 604800, "until": BASE + 30 * 86400}, T)
        e.validate(self.p | {"lead": 6, "earliest": BASE + 14, "until": BASE + 20}, T)

    def test_key_pin_permissions_and_scope(self):
        self.key.chmod(0o644)
        with self.assertRaises(ValueError):
            e.begin(self.home, self.p, self.key)
        self.key.chmod(0o600)
        alias = self.tmp / "alias"
        alias.symlink_to(self.key)
        with self.assertRaises(ValueError):
            e.begin(self.home, self.p, alias)
        e.begin(self.home, self.p, self.key)
        self.now = T + 2000
        raw = packet()["body"].encode()
        for origin, key in (("https://shop.invalid", SECRET), (e.c.LAB, "0" * 64)):
            self.key.write_bytes(e.c.compact({"origin": origin, "secret": key}))
            with self.assertRaises(ValueError):
                e.receive(self.home, self.key, raw, sign(raw, key))
        self.assertIsNone(e.pending(self.home))
        self.assertNotIn(SECRET, (self.home / "watch.json").read_text())

    def test_signature_exact_bytes_shape_and_boundaries(self):
        e.begin(self.home, self.p, self.key)
        self.now = T + 2000
        raw = packet()["body"].encode()
        for text, signature in [
            (raw + b" ", sign(raw)),
            (raw, sign(raw)[:-1]),
            (raw, None),
            (raw, "한" * 44),
            (raw, "0" * 44),
        ]:
            with self.assertRaises(ValueError):
                e.receive(self.home, self.key, text, signature)
        for text in (
            raw.replace(b'"arg":', b'"arg":{},"arg":'),
            raw.replace(e.ACTION.encode(), b"invalid"),
            raw.ljust(513),
            b"[]",
        ):
            with self.assertRaises(ValueError):
                e.receive(self.home, self.key, text, sign(text))
        for edit in (
            {"product": True},
            {"product": 12},
            {"sku": "LEAD-A"},
            {"previous": False},
            {"instance": SALE.upper()},
            {"instance": "bad"},
            {"start": BASE + 3},
            {"previous": BASE + 2},
            {"previous": BASE + 24},
            {"end": BASE + 2},
            {"end": BASE + 24.0},
            {"read": BASE + 3},
            {"url": "https://else.invalid"},
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                self.send(**edit)
        self.assertIsNone(e.pending(self.home))
        padded = raw.ljust(512)
        self.assertEqual(
            e.receive(self.home, self.key, padded, sign(padded))["state"], "scheduled"
        )

    def test_ttl_and_registration_guard(self):
        e.begin(self.home, self.p, self.key)
        self.now = T + 62000
        with self.assertRaises(ValueError):
            self.send(end=BASE + 90)
        self.now -= 1
        for changes in ({"start": BASE + 1}, {"previous": BASE + 99}):
            self.assertEqual(self.send(end=BASE + 90, **changes)["state"], "unmatched")
        self.assertEqual(self.send(end=BASE + 90)["state"], "scheduled")
        self.now -= 1
        with self.assertRaises(ValueError):
            e.pending(self.home)
        with self.assertRaises(ValueError):
            e.tick(self.home, self.factory)
        self.factory.assert_not_called()

    def test_linked_corrections_only_and_early_clamp(self):
        self.assertEqual(self.schedule(early=True), T + 14000)
        self.now = T + 5000
        for edit in (
            {},
            {"previous": BASE + 24, "end": BASE + 16},
            {"previous": BASE + 20, "read": BASE + 4, "end": BASE + 16},
            {
                "instance": OTHER,
                "previous": BASE + 24,
                "end": BASE + 16,
                "read": BASE + 4,
            },
            {
                "start": BASE + 3,
                "previous": BASE + 24,
                "end": BASE + 16,
                "read": BASE + 4,
            },
        ):
            self.assertEqual(self.send(**edit)["state"], "unmatched")
        for sec, old, new, status, offset in (
            (5, 24, 16, "earlier", 8),
            (6, 16, 14, "earlier", 7),
            (7, 14, 23, "later", 14),
            (8, 23, 30, "same", 14),
        ):
            self.now = T + sec * 1000
            out = self.send(previous=BASE + old, end=BASE + new, read=BASE + sec)
            self.assertEqual(
                out,
                {"state": status, "next": T + offset * 1000, "hide": [], "alerts": []},
            )
            self.assertEqual(e.pending(self.home), out["next"])
        self.assertEqual(self.tick(8000)["state"], "wait")
        self.factory.assert_not_called()

    def test_no_early_consent_waits_for_preferred_even_after_shortening(self):
        self.schedule()
        self.now = T + 5000
        self.assertEqual(
            self.send(previous=BASE + 24, read=BASE + 5, end=BASE + 16)["state"], "same"
        )
        self.assertEqual(self.tick(13999)["spent"], 0)
        self.factory.assert_not_called()
        self.proof["end"] = BASE + 16
        r = self.tick(14000)
        self.assertEqual((r["state"], r["spent"], r["alerts"]), ("short", 1, []))
        self.assertIsNone(e.pending(self.home))

    def test_original_alert_and_fixed_lifetime_even_with_extension(self):
        self.schedule()
        out = self.tick(14000)
        self.assertEqual(
            out["alerts"],
            [
                {
                    "number": 1,
                    "checked": T + 14000,
                    "expires": T + 23000,
                    "hide_by": T + 22850,
                    "sku": "LEAD-B",
                    "total": 100000,
                }
            ],
        )
        self.now = T + 15000
        self.assertEqual(
            self.send(previous=BASE + 24, read=BASE + 15, end=BASE + 60)["hide"], []
        )
        self.assertEqual(e.state(self.home)["expires"], T + 23000)
        self.now += 1000
        self.assertEqual(
            self.send(previous=BASE + 60, read=BASE + 16, end=BASE + 24)["hide"], []
        )
        self.now += 1000
        self.assertEqual(
            self.send(previous=BASE + 24, read=BASE + 17, end=BASE + 23)["hide"], [1]
        )
        self.now += 1000
        self.assertEqual(
            self.send(previous=BASE + 23, read=BASE + 18, end=BASE + 60)["state"],
            "done",
        )
        self.assertEqual(self.tick(20000)["alerts"], [])
        self.cart.assert_called_once()

    def test_hide_on_missed_link_same_second_only_for_same_fresh_sale(self):
        self.schedule()
        self.tick(14000)
        changed = {"previous": BASE + 30, "read": BASE + 14, "end": BASE + 16}
        for edit in (
            {"read": BASE + 13},
            {"instance": OTHER},
            {"start": BASE + 3},
            {"end": BASE + 55},
        ):
            r = self.send(**(changed | edit))
            self.assertEqual((r["state"], r["hide"]), ("unmatched", []))
        out = self.send(**changed)
        self.assertEqual((out["state"], out["hide"]), ("retired", [1]))
        self.assertEqual(self.send(**changed)["hide"], [])

    def test_display_lease_explicit_cap_and_max_age(self):
        self.schedule()
        self.proof["end"] = BASE + 100
        alert = self.tick(14000)["alerts"][0]
        self.assertEqual((alert["expires"], alert["hide_by"]), (T + 44000, T + 23000))
        self.home = self.tmp / "bounded"
        self.now = T
        self.p["until"] = BASE + 22
        self.schedule()
        self.assertEqual(self.tick(14000)["alerts"][0]["expires"], T + 22000)

    def test_last_possible_display_millisecond(self):
        for extra, expected in [(0, "checked"), (1, "short")]:
            self.home = self.tmp / str(extra)
            self.now = T
            self.schedule()
            r = self.tick(23000 - e.MINIMUM + extra)
            self.assertEqual(r["state"], expected)
            self.assertEqual(len(r["alerts"]), 1 - extra)

    def test_expired_grant_never_spends(self):
        self.schedule()
        r = self.tick(120000 - e.MINIMUM + 1)
        self.assertEqual((r["state"], r["next"], r["spent"]), ("expired", None, 0))
        self.assertIsNone(e.pending(self.home))
        self.factory.assert_not_called()

    def test_replaced_instances_and_start_mismatch_never_rearm(self):
        for field, bad in [("instance", OTHER), ("start", BASE + 3)]:
            self.home = self.tmp / field
            self.now = T
            self.schedule(16, early=True, retry=True)
            with patch.dict(self.proof, {field: bad}):
                r = self.tick(8000)
            self.assertEqual(
                (r["state"], r["alerts"], r["next"]), ("replaced", [], None)
            )
            self.assertEqual(self.tick(14000)["state"], "done")
        self.assertEqual(self.cart.call_count, 2)

    def test_extension_requires_separate_retry_consent(self):
        self.schedule(16, early=True)
        r = self.tick(8000)
        self.assertEqual((r["state"], r["alerts"], r["next"]), ("premature", [], None))
        self.assertEqual(self.tick(14000)["state"], "done")
        self.cart.assert_called_once()

    def test_retry_reanchors_to_cart_then_shortens_and_spends_once(self):
        self.schedule(16, early=True, retry=True)
        r = self.tick(8000)
        self.assertEqual(
            (r["state"], r["spent"], r["next"], r["alerts"]),
            ("deferred", 1, T + 14000, []),
        )
        self.now = T + 9000
        self.assertEqual(
            self.send(read=BASE + 9, previous=BASE + 24, end=BASE + 19)["next"],
            T + 11000,
        )
        self.proof["end"] = BASE + 19
        self.assertEqual(self.tick(10999)["spent"], 1)
        second = self.tick(11000)
        self.assertEqual(
            (second["state"], second["spent"], len(second["alerts"])), ("checked", 2, 1)
        )
        self.assertEqual(self.tick(14000)["state"], "done")
        self.assertEqual(self.cart.call_count, 2)

    def test_second_extension_cannot_buy_third_attempt(self):
        self.schedule(16, early=True, retry=True)
        self.proof["end"] = BASE + 19
        self.assertEqual(self.tick(8000)["next"], T + 11000)
        self.proof["end"] = BASE + 30
        r = self.tick(11000)
        self.assertEqual(
            (r["state"], r["spent"], r["next"], r["alerts"]), ("premature", 2, None, [])
        )
        self.assertEqual(self.tick(14000)["spent"], 2)

    def test_request_crosses_preferred_time_cannot_claim_timely_start(self):
        self.schedule(16, early=True, retry=True)

        def slow(*args):
            self.now = T + 14000
            return self.quote(*args)

        self.cart.side_effect = slow
        r = self.tick(8000)
        self.assertEqual((r["state"], r["next"], r["alerts"]), ("premature", None, []))

    def test_failed_cart_debits_before_io_no_restart_retry(self):
        self.schedule(16, early=True, retry=True)

        def failed(*args):
            self.assertEqual(e.state(self.home)["spent"], 1)
            raise OSError("offline")

        self.cart.side_effect = failed
        with self.assertRaises(OSError):
            self.tick(8000)
        self.assertIsNone(e.pending(self.home))
        self.assertEqual(self.tick(14000)["state"], "done")
        self.cart.assert_called_once()

    def test_cart_result_past_grant_or_before_start_is_discarded(self):
        for offset in (120000, 13999):
            self.home = self.tmp / str(offset)
            self.now = T
            self.schedule()

            def finish(*args, offset=offset):
                result = self.quote(*args)
                self.now = T + offset
                return result

            self.cart.side_effect = finish
            with self.assertRaises(ValueError):
                self.tick(14000)
            state = e.state(self.home)
            self.assertEqual(
                (state["spent"], state["next"], state["phase"]), (1, None, "consumed")
            )

    def test_corrupt_schedule_cannot_bypass_no_early_grant_or_budget(self):
        self.schedule()
        for override in ({"next": T + 3000}, {"next": T + 14000, "spent": 1}):
            with e.memory.exclusive(self.home) as fd:
                e.memory.save(self.home, fd, e.state(self.home) | override)
            with self.assertRaises(ValueError):
                self.tick(override["next"] - T)
        self.factory.assert_not_called()

    def test_stop_during_cart_discards_valid_result(self):
        self.schedule()
        entered = Event()
        resume = Event()

        def blocked(*args):
            reply = self.quote(*args)
            entered.set()
            self.assertTrue(resume.wait(3))
            return reply

        self.cart.side_effect = blocked
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.tick, 14000)
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(
                    e.stop(self.home),
                    {"state": "stopped", "next": None, "alerts": [], "hide": [1]},
                )
            finally:
                resume.set()
            with self.assertRaises(ValueError):
                pending.result(timeout=3)
        self.assertEqual(e.memory.current(self.home), {"stopped": True})
        with self.assertRaises(ValueError):
            self.send()
        with self.assertRaises(ValueError):
            e.tick(self.home, self.factory)

    def test_concurrent_due_calls_open_only_one_guest_cart(self):
        self.schedule()
        self.now = T + 14000
        with ThreadPoolExecutor(max_workers=4) as pool:
            states = list(
                pool.map(lambda _: e.tick(self.home, self.factory)["state"], range(4))
            )
        self.assertCountEqual(states, ["checked", "done", "done", "done"])
        self.factory.assert_called_once_with(e.c.LAB)
        self.cart.assert_called_once()

    def test_run_refreshes_due_then_handles_retry_and_finishes(self):
        self.schedule(16, early=True, retry=True)

        def step(delta):
            self.assertGreater(delta, 0)
            self.assertLessEqual(delta, 0.25)
            self.now += round(delta * 1000)
            if self.now == T + 4000:
                self.assertEqual(
                    self.send(previous=BASE + 16, read=BASE + 4, end=BASE + 18)["next"],
                    T + 10000,
                )

        calls = []

        def quote(*args):
            calls.append(self.now)
            return self.quote(*args)

        self.cart.side_effect = quote
        with patch.object(e.time, "sleep", step):
            r = e.run(self.home, self.factory)
        self.assertEqual(
            (r["state"], r["spent"], calls), ("checked", 2, [T + 10000, T + 14000])
        )

    def test_above_even_with_retry_never_schedules_second_cart(self):
        self.schedule(16, early=True, retry=True)
        self.cart.side_effect = None
        self.cart.return_value = ([97500, 2500, 1, 100001], None)
        r = self.tick(8000)
        self.assertEqual((r["state"], r["next"], r["alerts"]), ("above", None, []))
        self.assertEqual(self.tick(14000)["spent"], 1)
        self.cart.assert_called_once()


class Cart(unittest.TestCase):
    def setUp(self):
        self.initial = body()
        self.initial["items"][0]["prices"] = MONEY | {"price": "97500"}
        self.client = Mock(
            host="offerwatch.invalid",
            ssl=None,
            lab=None,
            traffic=[],
            side_effect=self.serve,
        )
        self.active = Mock()
        self.conn = self.enterContext(
            patch.object(e.k.http.client, "HTTPSConnection")
        ).return_value
        self.enterContext(patch.object(e.c, "millis", return_value=T + 14000))
        self.nonce = "1" * 32
        self.enterContext(
            patch.object(e.k.secrets, "token_hex", return_value=self.nonce)
        )
        self.window = {
            "campaign": "launch",
            "instance": SALE,
            "from": BASE + 2,
            "until": BASE + 24,
            "read": BASE + 14,
            "check": self.nonce,
        }
        self.response = self.conn.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.headers.get_content_type.return_value = "application/json"
        self.headers = {
            "Age": "0",
            "X-OfferWatch-Rates": self.nonce,
            "Cart-Token": "updated",
        }
        self.response.getheader = self.headers.get

    def serve(self, path, token, data):
        if path.endswith("/add-item"):
            return e.c.compact(self.initial), "session"
        address = ADDRESS if token else {"country": "KR", "postcode": ""}
        return e.c.compact(
            {
                "items": [],
                "coupons": [],
                "errors": [],
                "billing_address": address,
                "shipping_address": address,
            }
        ), "setup"

    def call(self, fee=0):
        check = body(fee)
        check["items"][0]["extensions"] = {"offerwatch-window": self.window}
        self.response.read.return_value = e.c.compact(check)
        return e.cart(self.client, grant(), self.active)

    def test_guest_cart_and_fresh_sale_proof(self):
        values, proof = self.call()
        self.assertEqual(values, [97500, 2500, 0, 100000])
        self.assertEqual(proof, {"instance": SALE, "start": BASE + 2, "end": BASE + 24})
        self.assertEqual(
            [call.args[0] for call in self.client.call_args_list],
            [e.k.s.CART + tail for tail in ("", "/update-customer", "/add-item")],
        )
        self.assertIsNone(self.client.call_args_list[0].args[1])
        self.assertEqual(self.client.call_args.args[2], {"id": 11, "quantity": 1})
        read = self.conn.request.call_args
        self.assertEqual(read.args, ("GET", e.k.s.CART))
        headers = read.kwargs["headers"]
        self.assertEqual(headers["Cart-Token"], "session")
        self.assertEqual(headers["X-OfferWatch-Check"], self.nonce)
        self.assertNotIn("Cookie", headers)
        self.assertEqual(self.active.call_count, 4)
        self.conn.close.assert_called_once()

    def test_rejects_cached_or_changed_receipts_and_new_fee(self):
        for changes in (
            {"check": "2" * 32},
            {"read": BASE + 13},
            {"until": BASE + 14},
            {"instance": "bad"},
        ):
            with (
                self.subTest(changes=changes),
                patch.dict(self.window, changes),
                self.assertRaises(ValueError),
            ):
                self.call()
        for change in ({"Age": "1"}, {"X-OfferWatch-Rates": "wrong"}):
            with patch.dict(self.headers, change), self.assertRaises(ValueError):
                self.call()
        with self.assertRaises(ValueError):
            self.call(fee=1)

    def test_cart_unit_price_and_shipping_fail_before_repeat(self):
        prices = self.initial["items"][0]["prices"]
        for edits in (
            {"price": "97501"},
            {"price": "097500"},
            {"currency_code": "USD"},
            {"currency_minor_unit": False},
        ):
            with (
                self.subTest(edits=edits),
                patch.dict(prices, edits),
                self.assertRaises(ValueError),
            ):
                self.call()
        self.initial = body(freight=2501)
        self.initial["items"][0]["prices"] = prices
        with self.assertRaises(ValueError):
            self.call()
        self.initial = body(fee=1)
        self.initial["items"][0]["prices"] = prices
        self.assertEqual(self.call(), ([97500, 2500, 1, 100001], None))
        self.conn.request.assert_not_called()


# A deterministic clock across independent Python processes. The ZIP supplies the
# entry point and all imports. Refuse accidental network activity in these tests.
LAUNCH = """
import runpy,sys,time
def local(event, args):
    if event in ('socket.connect','socket.getaddrinfo'):
        raise AssertionError('unexpected network request')
sys.addaudithook(local)
now=int(sys.argv[1])
time.time_ns=lambda: now*1000000
sys.argv=sys.argv[2:]
runpy.run_path(sys.argv[0],run_name="__main__")
"""


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.zip = self.tmp / "watch.zip"
        self.zip.write_bytes(kit.package())
        self.key = self.tmp / "secret.json"
        self.key.touch(mode=0o600)
        self.key.write_bytes(e.c.compact({"origin": e.c.LAB, "secret": SECRET}))
        self.now = T

    def invoke(self, action, *flags, data=b"", ok=True):
        args = [action]
        if action != "demo":
            args.append("device")
        if action in ("begin", "receive"):
            args.extend(["--store-key", self.key.name])
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                LAUNCH,
                str(self.now),
                self.zip,
                *args,
                *flags,
            ],
            input=data if isinstance(data, bytes) else e.c.compact(data),
            capture_output=True,
            timeout=8,
            cwd=self.tmp,
            check=False,
        )
        self.assertNotIn(SECRET.encode(), proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode, 0 if ok else 2, proc.stderr)
        if not ok:
            self.assertFalse(proc.stdout)
            self.assertNotIn(b"Traceback", proc.stderr)
            return None
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(len(proc.stdout.splitlines()), 1)
        return json.loads(proc.stdout)

    def test_demo_core_and_delivery_zip_no_preinstalled_artifacts(self):
        expected = {
            "simulation": True,
            "planned_seconds": [14, 8, 14],
            "at_8s": "wait",
            "carts": 1,
            "total": 100000,
        }
        self.assertEqual(demo(), expected)
        self.assertEqual(self.invoke("demo"), expected)
        self.zip.write_bytes(kit.core())
        proc = subprocess.run(
            [sys.executable, "-I", "-B", self.zip, "demo"],
            capture_output=True,
            check=True,
            timeout=8,
            cwd=self.tmp,
        )
        self.assertEqual(json.loads(proc.stdout), expected)

    def test_rejects_abbreviated_or_incomplete_consent_and_duplicate_grants(self):
        for flags in (
            [],
            ["--guest"],
            ["--guest-cart", "--allow"],
            ["--guest-cart", "--extension-retry"],
        ):
            self.invoke("begin", *flags, data=grant(), ok=False)
        for text in (
            e.c.compact(grant()).replace(b'"lead":', b'"lead":9,"lead":'),
            e.c.compact(grant()).ljust(8193),
            b"{",
        ):
            self.invoke("begin", "--guest-cart", data=text, ok=False)
        self.assertFalse((self.tmp / "device").exists())

    def test_restart_receipt_scope_and_revocation(self):
        options = ["--guest-cart", "--allow-early", "--extension-retry"]
        self.assertEqual(
            self.invoke("begin", *options, data=grant()),
            {"state": "armed", "next": None},
        )
        state = e.state(self.tmp / "device")
        self.assertIs(state["early"], True)
        self.assertEqual(state["limit"], 2)
        self.assertEqual(
            self.invoke("run"),
            {"state": "wait", "spent": 0, "next": None, "hide": [], "alerts": []},
        )
        self.now += 2000
        for bad in (
            packet() | {"extra": 1},
            packet() | {"body": {}},
            packet() | {"signature": "0" * 44},
            e.c.compact(packet()).ljust(2049),
        ):
            self.invoke("receive", data=bad, ok=False)
        self.assertEqual(self.invoke("pending"), {"next": None})
        msg = packet(end=BASE + 16)
        self.assertEqual(
            self.invoke("receive", data=msg),
            {"state": "scheduled", "next": T + 8000, "hide": [], "alerts": []},
        )
        self.assertEqual(self.invoke("receive", data=msg)["state"], "unmatched")
        self.assertEqual(self.invoke("pending"), {"next": T + 8000})
        self.assertEqual(
            self.invoke("tick"),
            {"state": "wait", "spent": 0, "next": T + 8000, "hide": [], "alerts": []},
        )
        self.assertEqual(
            self.invoke("stop"),
            {"state": "stopped", "next": None, "alerts": [], "hide": [1]},
        )
        self.invoke("tick", ok=False)
        self.invoke("receive", data=msg, ok=False)
        self.invoke("begin", *options, data=grant(), ok=False)
        self.assertEqual(e.memory.current(self.tmp / "device"), {"stopped": True})


if __name__ == "__main__":
    unittest.main()
