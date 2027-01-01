"""No store or network. Validate consent, evidence, partial writes and expiry."""

import json
import subprocess
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tools import swift as s
from tools.agenda_demo import BASE, offer, policy
from tools.nativewatch_demo import packet

P = policy() | {"reads": 2, "cadence": 40}
START = BASE + 6
READ = START + 1
KEY = "one-test-token"
c = s.c


class Fake:
    def __init__(self, when, blank):
        self.when = when
        self.blank = blank
        self.traffic = []

    def __call__(self, path, token=None, payload=None):
        if token is not None or payload is not None:
            raise AssertionError("unexpected serial write")
        if path == s.sprint.CART:
            raw = c.compact(self.blank)
            key = KEY
        else:
            if path != c.API + "products/11":
                raise AssertionError("unexpected lookup")
            raw = c.compact(
                offer(self.when // 1000, START, START + 30) | {"extensions": []}
            )
            key = None
        self.traffic.append([self.when, self.when, 200, len(raw)])
        return raw, key


class Swift(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(self.tmp).resolve() / "grant"
        self.now = BASE * 1000
        self.enterContext(patch.object(c, "millis", lambda: self.now))
        blank = {"country": "KR", "postcode": ""}
        self.blank = {
            "items": [],
            "items_count": 0,
            "errors": [],
            "coupons": [],
            "shipping_address": blank.copy(),
            "billing_address": blank.copy(),
        }
        self.body = s.example_batch(START, READ)
        self.sent = []
        self.created = []

    def factory(self, origin):
        self.assertEqual(origin, c.LAB)
        self.created.append(self.now)
        return Fake(self.now, self.blank)

    def send(self, fetch, key, body):
        self.assertEqual(key, KEY)
        self.sent.append(body)
        raw = c.compact(self.body)
        fetch.traffic.append([self.now, self.now, 207, len(raw)])
        return raw

    def tick(self, send=None):
        return s.tick(self.home, self.factory, _send=send or self.send)

    def arm(self):
        self.assertEqual(s.begin(self.home, P)["state"], "armed")
        self.assertEqual(self.tick()["state"], "regular")
        self.now = START * 1000
        self.assertEqual(s.notice(self.home, packet())["state"], "moved")
        self.assertEqual(s.notice(self.home, packet())["state"], "unchanged")
        self.assertEqual(len(self.created), 1)
        self.now = READ * 1000

    def test_consent_and_one_guest_cart(self):
        self.arm()
        result = self.tick()
        self.assertEqual([r[2] for r in result["private"]], [200, 207])
        self.assertEqual(result["subcodes"], [200, 201])
        self.assertEqual(result["values"], [97500, 2500, 0, 100000])
        self.assertEqual(result["alerts"][0]["total"], 100000)
        self.assertEqual(result["proof"]["read"], READ)
        self.assertNotIn(KEY, str(result))
        self.assertEqual(self.tick()["state"], "done")
        self.assertEqual(len(self.created), 3)
        self.assertEqual(len(self.sent), 1)
        payload = self.sent[0]
        self.assertEqual(payload["validation"], "require-all-validate")
        address = {"country": "KR", "postcode": "04524", "city": "", "state": ""}
        a, b = payload["requests"]
        for obj, path in ((a, "update-customer"), (b, "add-item")):
            self.assertEqual(obj["path"], "/wc/store/v1/cart/" + path)
            self.assertEqual(obj["method"], "POST")
            self.assertEqual(obj["headers"], {"Cart-Token": KEY})
        self.assertEqual(
            a["body"], {"shipping_address": address, "billing_address": address}
        )
        self.assertEqual(b["body"], {"id": 11, "quantity": 1})

    def test_older_grant_cannot_opt_in_by_tick(self):
        s.native.begin(self.home, P)
        for run in (
            self.tick,
            lambda: s.notice(self.home, packet()),
            lambda: s.stop(self.home),
        ):
            with self.assertRaises(ValueError):
                run()
        self.assertEqual(s.a.state(self.home)["reads"], 0)
        self.assertEqual(self.created, [])

    def test_cli_requires_batch_flag(self):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "tools.swift",
                "begin",
                str(self.home),
                "--guest-cart",
                "--updates",
                "--recheck",
                "--moves",
                "4",
            ],
            input=c.compact(P),
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--batch", result.stderr)
        self.assertFalse(self.home.exists())

    def test_unknown_and_partial_codes(self):
        for codes in (
            [],
            [200],
            [200, 201, 201],
            [201, 200],
            [200, 200],
            [400, 201],
            [200, 500],
            [200, True],
            [200, 201.0],
        ):
            with self.subTest(codes=codes), self.assertRaises(ValueError):
                template = self.body["responses"][0]
                s.responses(
                    c.compact({"responses": [template | {"status": i} for i in codes]})
                )
        with self.assertRaises(ValueError):
            s.responses(b'{"responses":[],"responses":[]}')
        self.body["responses"][0]["headers"]["cart-token"] = "duplicate"
        with self.assertRaises(ValueError):
            s.responses(c.compact(self.body))

    def test_fresh_cart_must_be_empty_and_anonymous_before_post(self):
        self.arm()
        self.blank["billing_address"]["email"] = "test"
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.tick()["state"], "done")

    def test_failure_after_debit_never_retries(self):
        self.arm()
        self.body["responses"][1]["status"] = 409
        with self.assertRaises(ValueError):
            self.tick()
        final = self.tick()
        self.assertEqual(
            (final["state"], final["reads"], final["spent"], final["alerts"]),
            ("done", 2, 1, []),
        )
        self.assertEqual(len(self.sent), 1)

    def test_timeout_after_write(self):
        self.arm()

        def fail(*args):
            self.send(*args)
            raise TimeoutError()

        with self.assertRaises(TimeoutError):
            self.tick(fail)
        self.assertEqual(self.tick()["state"], "done")
        self.assertEqual(len(self.sent), 1)

    def test_stop_during_batch_suppresses_alert(self):
        self.arm()

        def revoke(*args):
            raw = self.send(*args)
            s.stop(self.home)
            return raw

        with self.assertRaises(ValueError):
            self.tick(revoke)
        self.assertEqual(s.memory.current(self.home), {"stopped": True})

    def test_previous_second_proof_must_be_within_real_request(self):
        self.arm()
        self.now += 990

        def crossing(*args):
            raw = self.send(*args)
            self.now += 100
            return raw

        self.assertEqual(self.tick(crossing)["state"], "checked")

    def test_outdated_proof(self):
        self.arm()
        self.body = s.example_batch(START, READ - 1)
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(self.tick()["state"], "done")

    def test_display_time_exact_boundary_and_one_ms_late(self):
        for delta, state in ((600, "checked"), (601, "short")):
            self.home = Path(self.tmp).resolve() / str(delta)
            self.now = BASE * 1000
            self.created.clear()
            self.sent.clear()
            self.arm()
            self.body["responses"][1]["body"]["items"][0]["extensions"][s.a.FIELD][
                "end"
            ] = READ + 5
            self.now += delta
            result = self.tick()
            self.assertEqual(result["state"], state)
            self.assertEqual(len(result["alerts"]), int(delta == 600))
            self.assertEqual(self.tick()["state"], "done")

    def test_original_serial_quote_agrees_on_evidence(self):
        self.arm()
        responses = self.body["responses"]

        def serial(path, key, body):
            if path == s.sprint.CART:
                return self.factory(c.LAB)(path, key, body)
            i = s.ROUTES.index(path.removeprefix("/wp-json"))
            self.assertEqual(body, s.request(KEY, 11)["requests"][i]["body"])
            return c.compact(responses[i]["body"]), responses[i]["headers"][
                "Cart-Token"
            ]

        values, proof, _ = s.a.quote(serial, P, lambda: None)
        result = self.tick()
        self.assertEqual((result["values"], result["proof"]), (values, proof))

    def test_disagreement_with_public_unit(self):
        self.arm()
        self.body["responses"][1]["body"]["items"][0]["extensions"][s.a.FIELD][
            "unit"
        ] = 97499
        result = self.tick()
        self.assertEqual(result["state"], "changed")
        self.assertFalse(result["alerts"])

    def test_no_checkout_until_regular_price_first(self):
        s.begin(self.home, P)
        self.now = READ * 1000
        self.assertEqual(self.tick()["state"], "existing")
        self.assertEqual(len(self.created), 1)
        self.assertEqual(self.sent, [])

    def test_expired_grant_skips_even_public_read(self):
        s.begin(self.home, P)
        self.now = P["until"] * 1000
        self.assertEqual(self.tick()["state"], "expired")
        self.assertEqual(self.created, [])

    def test_wrong_shipping_and_unknown_evidence(self):
        self.arm()
        for index, fields, bad in (
            (0, ["shipping_address", "postcode"], "34567"),
            (0, ["items"], [{}]),
            (0, ["errors"], [{}]),
            (1, ["items", 0, "sku"], "OTHER"),
            (1, ["items", 0, "prices", "price"], "97501"),
            (1, ["items", 0, "quantity"], 2),
            (1, ["coupons"], ["bad"]),
            (1, ["shipping_rates", 0, "shipping_rates", 0, "price"], "2499"),
            (1, ["shipping_rates", 0, "destination", "country"], "JP"),
            (1, ["totals", "total_price"], "99999"),
            (1, ["totals", "total_tax"], "10"),
        ):
            self.body = s.example_batch(START, READ)
            obj = self.body["responses"][index]["body"]
            for field in fields[:-1]:
                obj = obj[field]
            obj[fields[-1]] = bad
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                s.quote(self.factory(c.LAB), P, lambda: None, self.send)
        self.body = s.example_batch(START, READ)
        self.body["responses"][1]["body"]["items"][0]["extensions"] = {}
        self.assertEqual(self.tick()["state"], "unconfirmed")

    def test_html_reader_and_no_early_cart(self):
        self.arm()

        def read(fetch, grant):
            return {"sale": True, "unit": 97501, "check_at": None}

        result = s.tick(self.home, self.factory, reader=read, _send=self.send)
        self.assertEqual(result["state"], "above")
        self.assertEqual(len(self.created), 2)
        self.assertEqual(self.sent, [])

    def test_outer_http_envelope_and_no_nonce(self):
        fetch = SimpleNamespace(
            host="offerwatch.invalid", ssl=None, lab=None, traffic=[]
        )
        body = c.compact(self.body)
        envelope = s.request(KEY, 11)
        conn = MagicMock()
        resp = conn.getresponse.return_value.__enter__.return_value
        resp.headers = Message()
        resp.headers["Content-Type"] = "application/json; charset=UTF-8"
        resp.getheader.side_effect = resp.headers.get
        resp.read.return_value = body
        with patch.object(s.http.client, "HTTPSConnection", return_value=conn):
            for code in (200, 201, 301, 400, 503):
                resp.status = code
                with self.subTest(code=code), self.assertRaises(ValueError):
                    s.post(fetch, KEY, envelope)
            resp.status = 207
            self.assertEqual(s.post(fetch, KEY, envelope), body)
            args = conn.request.call_args.args
            self.assertEqual(args[:2], ("POST", c.API + "batch"))
            self.assertEqual(json.loads(args[2]), envelope)
            self.assertEqual(args[3]["Cart-Token"], KEY)
            self.assertNotIn("Nonce", args[3])
            self.assertNotIn("Cookie", args[3])
            resp.headers["Content-Length"] = str(len(body) + 1)
            with self.assertRaises(ValueError):
                s.post(fetch, KEY, envelope)
