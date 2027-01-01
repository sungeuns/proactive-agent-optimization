"""Exercise one-shot ownership, consent and quote guards. No traffic leaves this test."""

import io
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stdout
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from tools import handoff as h
from tools import handoff_demo as d


@contextmanager
def armed(stage="final", shop=None, policy=None):
    shop = shop or d.Shop(before=d.FREE, after=d.FREE, end=50)
    with (
        TemporaryDirectory() as directory,
        patch.object(h.c, "millis", lambda: d.T + shop.now),
        patch.object(h, "steady", lambda: shop.now),
    ):
        path = Path(directory).resolve() / "trial"
        shop.now = -6000
        h.begin(path, policy or d.POLICY, stage)
        shop.now = 0
        yield path, shop


def ready(message, check):
    return True


def never(*args):
    raise AssertionError("Unexpected owner request")


def tick(path, shop, owner=ready):
    def factory(origin):
        h.require(origin == d.POLICY["origin"])
        return shop

    return h.tick(path, owner, factory)


class Lifecycle(unittest.TestCase):
    def test_offline_rank_changes(self):
        with patch.object(h.http.client, "HTTPSConnection", side_effect=never):
            report = d.demo()
        self.assertTrue(report["offline"])
        self.assertEqual(
            report["trials"],
            {
                "start": {
                    "state": "checked",
                    "sku": ["LEAD-A"],
                    "ms": 4900,
                    "requests": 5,
                    "restart": "done",
                },
                "list": {
                    "state": "checked",
                    "sku": ["LEAD-A"],
                    "ms": 4500,
                    "requests": 5,
                    "restart": "done",
                },
                "address": {
                    "state": "checked",
                    "sku": ["LEAD-A"],
                    "ms": 4200,
                    "requests": 5,
                    "restart": "done",
                },
                "final": {
                    "state": "reranked",
                    "sku": [],
                    "ms": 3400,
                    "requests": 5,
                    "restart": "done",
                },
            },
        )

    def test_pauses_once_and_exposes_no_grant_to_owner(self):
        for stage, position in h.STEPS.items():
            with self.subTest(stage=stage), armed(stage) as (path, shop):
                log = []

                def owner(msg, check, log=log):
                    self.assertEqual(set(msg), {"id", "state", "before"})
                    self.assertRegex(msg["id"], r"^[0-9a-f]{32}$")
                    self.assertLess(check(), msg["before"])
                    log.append((msg, len(shop.traffic)))
                    return True

                result = tick(path, shop, owner)
                self.assertEqual(
                    [(m["state"], i) for m, i in log],
                    [("wait-ready", position), ("confirm-ready", 5)],
                )
                self.assertNotEqual(log[0][0]["id"], log[1][0]["id"])
                self.assertEqual(result["state"], "checked")
                (a,) = result["alerts"]
                self.assertEqual(
                    [a["number"], a["sku"], a["total"]], [1, "LEAD-A", 100000]
                )
                self.assertEqual(a["show_by"], shop.traffic[-1][1] + 250)
                self.assertLess(a["show_by"], a["hide_by"])
                self.assertLess(a["hide_by"], a["expires"])
                self.assertIsNone(h.pending(path)["next"])
                self.assertEqual(tick(path, shop, never)["state"], "done")
                self.assertEqual(len(shop.traffic), 5)
                text = (path / "watch.json").read_text()
                for secret in ("synthetic", "04524", log[-1][0]["id"]):
                    self.assertNotIn(secret, text)

    def test_due_and_skipping_earlier_turns(self):
        policy = d.POLICY | {"times": [d.BASE, d.BASE + 5, d.BASE + 10]}
        with armed("start", policy=policy) as (path, shop):
            shop.now = -1
            self.assertEqual(h.pending(path), {"next": d.T})
            self.assertEqual(tick(path, shop, never)["state"], "wait")
            shop.now = 5000
            result = tick(path, shop, lambda *_: False)
            self.assertEqual(result["state"], "not-ready")
            self.assertEqual(result["next"], d.T + 10000)
            self.assertEqual(h.current(path)["index"], 2)
            self.assertFalse(h.current(path)["spent"])
            self.assertEqual(shop.traffic, [])
            shop.now = 10000
            self.assertEqual(tick(path, shop)["state"], "checked")

    def test_invalid_or_current_grant(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(h.c, "millis", return_value=d.T - 1),
        ):
            path = Path(tmp).resolve() / "trial"
            for changes in (
                {"lead": 5},
                {"watch": d.WATCH * 4},
                {"shipping": False},
                {"times": [d.BASE - 1]},
                {"times": [d.BASE, d.BASE + 4]},
                {"until": d.BASE + 5},
            ):
                with self.subTest(fields=list(changes)), self.assertRaises(ValueError):
                    h.begin(path, d.POLICY | changes, "final")
                self.assertFalse(path.exists())

    def test_decline_consumes_cart_not_another_attempt(self):
        policy = d.POLICY | {"times": [d.BASE, d.BASE + 10]}
        for state, counts in (("wait-ready", 4), ("confirm-ready", 5)):
            for refused in (False, 1, None, "yes"):
                with (
                    self.subTest(state=state, refused=refused),
                    armed(policy=policy) as (path, shop),
                ):
                    result = tick(
                        path,
                        shop,
                        lambda m, c, refused=refused, state=state: (
                            refused if m["state"] == state else True
                        ),
                    )
                    self.assertEqual(
                        (result["state"], result["alerts"]), ("not-ready", [])
                    )
                    self.assertTrue(h.current(path)["spent"])
                    shop.now = 10000
                    self.assertEqual(tick(path, shop, never)["state"], "done")
                    self.assertEqual(len(shop.traffic), counts)

    def test_revoke_between_requests(self):
        for state in ("wait-ready", "confirm-ready"):
            with self.subTest(state=state), armed() as (path, shop):

                def revoke(msg, check, state=state):
                    if msg["state"] == state:
                        self.assertEqual(h.stop(path)["hide"], [1])
                    return True

                with self.assertRaises((ValueError, KeyError)):
                    tick(path, shop, revoke)
                self.assertEqual(h.memory.current(path), {"stopped": True})
                with self.assertRaises((ValueError, KeyError)):
                    tick(path, shop)
                self.assertEqual(len(shop.traffic), 4 if state == "wait-ready" else 5)

    def test_competing_owners_share_single_flight(self):
        parked, release, second = Event(), Event(), Event()
        with armed() as (path, shop), ThreadPoolExecutor(2) as pool:

            def owner(msg, check):
                if msg["state"] == "confirm-ready":
                    parked.set()
                    self.assertTrue(release.wait(3))
                return True

            def competing():
                second.set()
                return tick(path, shop, never)

            first = pool.submit(tick, path, shop, owner)
            try:
                self.assertTrue(parked.wait(3))
                other = pool.submit(competing)
                self.assertTrue(second.wait(3))
                self.assertFalse(other.done())
            finally:
                release.set()
            self.assertEqual(first.result(3)["state"], "checked")
            self.assertEqual(other.result(3)["state"], "done")
            self.assertEqual(len(shop.traffic), 5)

    def test_revoke_after_issuance(self):
        with armed() as (path, shop):
            self.assertEqual(len(tick(path, shop)["alerts"]), 1)
            self.assertEqual(
                h.stop(path),
                {"state": "stopped", "hide": [1], "alerts": [], "next": None},
            )
            with self.assertRaises((ValueError, KeyError)):
                h.pending(path)


class Timing(unittest.TestCase):
    def assert_no_issue(self, path, shop, owner):
        try:
            result = tick(path, shop, owner)
        except ValueError:
            return
        self.assertEqual(result["state"], "not-ready")
        self.assertEqual(result["alerts"], [])

    def test_wait_ready_deadline_exclusive(self):
        for delay, accepted in ((14999, True), (15000, False), (15001, False)):
            with self.subTest(delay=delay), armed("start") as (path, shop):

                def wait(msg, check, delay=delay):
                    if msg["state"] == "wait-ready":
                        self.assertEqual(msg["before"], d.T + 15000)
                        shop.now += delay
                    return True

                if accepted:
                    self.assertEqual(tick(path, shop, wait)["state"], "checked")
                else:
                    self.assert_no_issue(path, shop, wait)
                    self.assertEqual(shop.traffic, [])

    def test_confirm_wall_and_steady_cutoffs(self):
        for clock in ("steady", "wall", "both"):
            for delay in (250, 251, 800):
                with self.subTest(clock=clock, delay=delay), armed() as (path, shop):
                    offsets = [0, 0]

                    def late(msg, check, clock=clock, delay=delay, offsets=offsets):
                        if msg["state"] == "confirm-ready":
                            self.assertEqual(msg["before"], shop.traffic[-1][1] + 251)
                            offsets[0] = 0 if clock == "wall" else delay
                            offsets[1] = 0 if clock == "steady" else delay
                        return True

                    with (
                        patch.object(
                            h, "steady", lambda offsets=offsets: shop.now + offsets[0]
                        ),
                        patch.object(
                            h.c,
                            "millis",
                            lambda offsets=offsets: d.T + shop.now + offsets[1],
                        ),
                    ):
                        if delay == 250:
                            self.assertEqual(tick(path, shop, late)["state"], "checked")
                        else:
                            self.assert_no_issue(path, shop, late)
                    self.assertTrue(h.current(path)["spent"])
                    self.assertEqual(len(shop.traffic), 5)

    def test_reversed_clocks_and_excessive_skew(self):
        for wall, mono in ((0, -1), (-1, 0), (0, 1001), (1001, 0)):
            with self.subTest(wall=wall, mono=mono), armed() as (path, shop):
                offsets = [0, 0]

                def owner(msg, check, offsets=offsets, wall=wall, mono=mono):
                    self.assertEqual(msg["state"], "wait-ready")
                    check()
                    offsets[:] = [wall, mono]
                    return True

                with (
                    patch.object(
                        h.c,
                        "millis",
                        lambda offsets=offsets: d.T + shop.now + offsets[0],
                    ),
                    patch.object(
                        h, "steady", lambda offsets=offsets: shop.now + offsets[1]
                    ),
                ):
                    self.assert_no_issue(path, shop, owner)
                self.assertEqual(len(shop.traffic), 4)

    def test_offer_margin_can_be_shorter_than_send_budget(self):
        for delay in (100, 101):
            shop = d.Shop(before=d.FREE, after=d.FREE, end=8)
            with self.subTest(delay=delay), armed(shop=shop) as (path, shop):

                def owner(msg, check, shop=shop, delay=delay):
                    if msg["state"] == "confirm-ready":
                        self.assertEqual(msg["before"], d.T + 2001)
                        shop.now += delay
                    return True

                if delay == 100:
                    result = tick(path, shop, owner)
                    self.assertEqual(result["alerts"][0]["show_by"], d.T + 2000)
                else:
                    self.assert_no_issue(path, shop, owner)

    def test_ended_grant_and_clock_rewind_before_restart(self):
        with armed() as (path, shop):
            shop.now = -6001
            with self.assertRaises(ValueError):
                h.pending(path)
            with self.assertRaises(ValueError):
                tick(path, shop, never)
            shop.now = 54001
            self.assertEqual(tick(path, shop, never)["state"], "done")
            self.assertFalse(shop.traffic)


class OwnerPipe(unittest.TestCase):
    def reply(self, pieces, at=0):
        request = {"state": "wait-ready", "id": "a" * 32, "before": 10}
        with (
            redirect_stdout(io.StringIO()) as output,
            patch.object(h.sys, "stdin", Mock()),
            patch.object(h.select, "select", return_value=([1], [], [])),
            patch.object(h.os, "read", side_effect=pieces),
        ):
            result = h.pipe(request, lambda: at)
        self.assertEqual(json.loads(output.getvalue()), request)
        return result

    def test_short_read_and_closed_pipe(self):
        self.assertTrue(self.reply([b'{"ready":"', b"a" * 32, b'"}\n']))
        self.assertFalse(self.reply([b'{"ready":"', b""]))
        self.assertFalse(self.reply([], at=10))
        self.assertFalse(self.reply([b"a" * 256]))

    def test_replayed_extra_and_duplicate_replies(self):
        good = b'{"ready":"' + b"a" * 32 + b'"}\n'
        for raw in (
            b'{"ready":true}\n',
            b'{"ready":"previous"}\n',
            b'{"price":1,"ready":"' + b"a" * 32 + b'"}\n',
            good + b"x",
        ):
            with self.subTest(raw=raw):
                self.assertFalse(self.reply([raw]))
        for raw in (
            good + good,
            b'{"ready":1,"ready":"' + b"a" * 32 + b'"}\n',
            b"[]\n",
            b"!\n",
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.reply([raw])


class Quotes(unittest.TestCase):
    def test_jumps_after_pick(self):
        for after in (d.PRICE, d.OUT, d.ALL):
            shop = d.Shop(before=d.FREE, after=after)
            with self.subTest(after=after), armed(shop=shop) as (path, shop):

                def wait(msg, check, shop=shop):
                    self.assertEqual(msg["state"], "wait-ready")
                    shop.now = 3000
                    return True

                with self.assertRaises(ValueError):
                    tick(path, shop, wait)
                self.assertEqual(tick(path, shop, never)["state"], "done")
                self.assertEqual(len(shop.traffic), 5)

    def test_packing_fee_before_submission(self):
        shop = d.Shop(before=d.FREE, after=d.ALL, edit=1000)
        with armed(shop=shop) as (path, shop):
            reply = tick(path, shop, never)
            self.assertEqual((reply["state"], reply["alerts"]), ("above", []))
            self.assertEqual(len(shop.traffic), 4)

    def test_no_qualified_products_never_spends_cart(self):
        with armed(shop=d.Shop(before=d.PRICE)) as (path, shop):
            self.assertEqual(tick(path, shop, never)["state"], "empty")
            self.assertFalse(h.current(path)["spent"])
            self.assertEqual(len(shop.traffic), 1)

    def test_new_instance_and_invalid_cart_data(self):
        for keys, value in (
            (("items", 0, "id"), 11),
            (("items", 0, "sku"), "LEAD-B"),
            (("items", 0, "quantity"), True),
            (
                ("items", 0, "extensions", h.p.b.FIELD, "instance"),
                "22334455-6677-4888-9999-112233445566",
            ),
            (("items", 0, "quantity_limits", "maximum"), 0),
            (("items", 0, "is_in_stock"), False),
            (("extensions", h.p.FIELD, "offers", 0, "packing"), 1),
            (("extensions", h.p.FIELD, "offers", 1, "read"), d.BASE + 9),
            (("extensions", h.p.FIELD, "offers", 2, "product"), 11),
            (("shipping_rates", 0, "shipping_rates", 0, "selected"), False),
            (("totals", "total_price"), "99999"),
            (("billing_address", "postcode"), "99999"),
            (("errors",), [{"code": "out_of_stock"}]),
        ):
            with self.subTest(keys=keys), armed() as (path, shop):
                original = shop.body

                def body(blank=False, original=original, keys=keys, value=value):
                    reply = original(blank)
                    if len(shop.traffic) == 4:
                        # Copy to avoid changing the shared mock address.
                        reply = json.loads(json.dumps(reply))
                        obj = reply
                        for key in keys[:-1]:
                            obj = obj[key]
                        obj[keys[-1]] = value
                    return reply

                with patch.object(shop, "body", body), self.assertRaises(ValueError):
                    tick(path, shop)
                self.assertTrue(h.current(path)["spent"])
                self.assertEqual(tick(path, shop, never)["state"], "done")

    def test_fresh_panel_with_different_ship_total_is_rejected(self):
        with armed() as (path, shop):

            def again(key):
                body = shop.body()
                body["shipping_rates"][0]["shipping_rates"][0]["price"] = "4000"
                body["totals"].update(total_shipping="4000", total_price="101500")
                return shop.reply(body)

            with patch.object(shop, "again", again), self.assertRaises(ValueError):
                tick(path, shop)
            self.assertEqual(len(shop.traffic), 5)

    def test_rejected_final_transport_never_asks_confirm(self):
        for problem in (ConnectionError(), ValueError()):
            with self.subTest(problem=problem), armed() as (path, shop):
                owner = Mock(return_value=True)
                with (
                    patch.object(shop, "again", side_effect=problem),
                    self.assertRaises(type(problem)),
                ):
                    tick(path, shop, owner)
                self.assertEqual(owner.call_count, 1)
                self.assertEqual(owner.call_args.args[0]["state"], "wait-ready")
                self.assertEqual(tick(path, shop, never)["state"], "done")
                self.assertEqual(len(shop.traffic), 4)

    def test_initial_transport_failure_consumes_time_slot_only(self):
        policy = d.POLICY | {"times": [d.BASE, d.BASE + 10]}
        with armed(policy=policy) as (path, shop):
            with self.assertRaises(OSError):
                h.tick(path, never, Mock(side_effect=OSError()))
            self.assertEqual(h.pending(path)["next"], d.T + 10000)
            self.assertFalse(h.current(path)["spent"])
            self.assertEqual(tick(path, shop, never)["state"], "wait")
            shop.now = 10000
            self.assertEqual(tick(path, shop)["state"], "checked")


class Transport(unittest.TestCase):
    def test_final_headers_validated_before_confirm(self):
        wire = h.p.wire
        for problem in (
            None,
            "rates",
            "nonce",
            "age",
            "vary",
            "token",
            "public",
            "status",
        ):
            with (
                self.subTest(problem=problem),
                armed() as (path, shop),
                patch.object(wire.http.client, "HTTPSConnection") as connect,
            ):
                # Use the real final-GET parser with only its connection replaced.
                client = wire.HTTPS.__new__(wire.HTTPS)
                client.host = "offerwatch.invalid"
                client.ssl = None
                client.lab = None
                client.traffic = shop.traffic
                conn = connect.return_value
                incoming = conn.getresponse.return_value.__enter__.return_value

                def supply(verb, path, *, headers, problem=problem, incoming=incoming):
                    self.assertEqual((verb, path), ("GET", h.p.sprint.CART))
                    nonce = headers[wire.PACKING]
                    self.assertEqual(nonce, headers[wire.CHECK])
                    response = Message()
                    response["Content-Type"] = "application/json"
                    response["Cache-Control"] = "private, no-store"
                    response["Vary"] = wire.PACKING if problem != "vary" else "Accept"
                    response["Cart-Token"] = "synthetic"
                    response[wire.PACKING] = nonce
                    if problem != "rates":
                        response[wire.RATES] = nonce if problem != "nonce" else "old"
                    if problem == "age":
                        response["Age"] = "1"
                    if problem == "token":
                        response["Cart-Token"] = "second"
                    if problem == "public":
                        response["Cache-Control"] = "public"
                    incoming.headers = response
                    incoming.status = 200 if problem != "status" else 503
                    incoming.read.return_value = h.c.compact(shop.body())

                conn.request.side_effect = supply
                owner = Mock(return_value=True)
                with patch.object(shop, "again", client.again):
                    if problem is None:
                        self.assertEqual(tick(path, shop, owner)["state"], "checked")
                        self.assertEqual(owner.call_count, 2)
                    else:
                        with self.assertRaises(ValueError):
                            tick(path, shop, owner)
                        self.assertEqual(owner.call_count, 1)
                        incoming.read.assert_not_called()
                conn.close.assert_called_once_with()
                self.assertEqual(tick(path, shop, never)["state"], "done")

    def test_interrupted_after_response_before_decode(self):
        with armed() as (path, shop):
            reply = shop.again

            def paused(key):
                raw = reply(key)
                shop.now += 251
                return raw

            owner = Mock(return_value=True)
            with patch.object(shop, "again", paused):
                result = tick(path, shop, owner)
            self.assertEqual(result["alerts"], [])
            self.assertEqual(result["state"], "short")
            self.assertEqual(owner.call_count, 1)


class Interruption(unittest.TestCase):
    def test_stop_before_appointment_prevents_access(self):
        with armed("start") as (path, shop):
            shop.now = -1000
            h.stop(path)
            shop.now = 1
            with self.assertRaises((KeyError, ValueError)):
                h.tick(path, never, never)
            self.assertFalse(shop.traffic)

    def test_revoked_during_final_transport(self):
        with armed() as (path, shop):
            reply = shop.again

            def revoked(key):
                result = reply(key)
                h.stop(path)
                return result

            owner = Mock(return_value=True)
            with (
                patch.object(shop, "again", revoked),
                self.assertRaises((KeyError, ValueError)),
            ):
                tick(path, shop, owner)
            self.assertEqual(owner.call_count, 1)
            self.assertEqual(h.memory.current(path), {"stopped": True})

    def test_first_approval_cannot_be_replayed_as_final(self):
        with armed() as (path, shop):
            used = []

            def owner(msg, check):
                used.append(msg["id"])
                replay = h.c.compact({"ready": used[0]}) + b"\n"
                with (
                    redirect_stdout(io.StringIO()),
                    patch.object(h.sys, "stdin", Mock()),
                    patch.object(h.select, "select", return_value=([1], [], [])),
                    patch.object(h.os, "read", return_value=replay),
                ):
                    return h.pipe(msg, check)

            result = tick(path, shop, owner)
            self.assertEqual(len(set(used)), 2)
            self.assertEqual((result["state"], result["alerts"]), ("not-ready", []))
            self.assertEqual(tick(path, shop, never)["state"], "done")
