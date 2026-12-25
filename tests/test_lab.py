"""Integration tests use real localhost sockets and an injectable business clock."""

import concurrent.futures
import json
import tempfile
import unittest
from unittest.mock import patch

from pao.core import LEASE, MAX_AGE, Agent, Merchant, encode
from pao.demo import offer, run
from pao.http import Lab, _request, bearer, signed


class WatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.now = 1800000000
        self.lab = Lab(self.tmp, clock=lambda: self.now, auto=False)
        self.lab.__enter__()
        self.addCleanup(self.lab.__exit__)
        self.lab.publish(self.product(1))

    def product(self, v, price=1000000, **kw):
        kw.setdefault("until", self.now + 7200)
        return offer(v, price, **kw)

    def watch(self, **kw):
        return self.lab.watch(approved=True, **kw)

    def send(self, row, change=None, extra=None):
        msg = json.loads(row["body"])
        if change:
            change(msg)
        body = encode(msg)
        headers = signed(row["secret"], row["sub"], row["event_id"], self.now, body)
        return self.lab.post_hint(body, {**headers, **(extra or {})})[0]

    def test_unsigned_user_and_admin(self):
        for path, key in [("/publish", self.lab.user_key), ("/mcp", self.lab.admin)]:
            self.assertEqual(
                _request(self.lab.store, "POST", path, b"{}", bearer(key))[0], 403
            )

    def test_challenge_and_refresh_identity(self):
        sid = self.watch()
        obj = self.lab.params(sid)
        self.assertNotIn("ceiling", str(obj))
        obj["arguments"] = dict(reversed(list(obj["arguments"].items())))
        self.assertEqual(self.lab.rpc("events/subscribe", obj)["id"], sid)
        self.assertEqual(self.lab.publish(self.product(2, 600000)), 1)
        self.assertEqual(self.lab.counts["verified"], 2)

    def test_grant_and_subscription_limits(self):
        with self.assertRaises(ValueError):
            self.lab.watch()
        self.assertEqual(self.lab.counts["offer_reads"], 0)
        for kw in (
            {"ttl": 0},
            {"ttl": LEASE + 1},
            {"ceiling": True},
            {"ceiling": 1000000},
            {"kind": "restock"},
        ):
            with self.assertRaises(ValueError):
                self.watch(**kw)
        self.assertEqual(self.lab.publish(self.product(2, 690000)), 0)

    def test_bad_callback_never_activated(self):
        with (
            patch.object(
                self.lab, "post_hint", return_value=(200, {"challenge": "incorrect"})
            ),
            self.assertRaises(ValueError),
        ):
            self.watch()
        self.assertEqual(self.lab.publish(self.product(2, 600000)), 0)

    def test_only_pinned_callback(self):
        sid = self.watch()
        params = self.lab.params(sid)
        params["delivery"]["url"] = "https://example.invalid/other"
        with patch.object(self.lab, "post_hint") as out:
            with self.assertRaises(ValueError):
                self.lab.rpc("events/subscribe", params)
            out.assert_not_called()

    def test_half_open_window(self):
        sid = self.watch(ttl=15)
        self.lab.publish(self.product(2, 700000))
        row = self.lab.shop.ready()[0]
        self.now += 15
        self.assertEqual(self.send(row), 410)
        self.lab.flush()
        self.assertFalse(self.lab.agent.receipts())
        self.assertFalse(self.lab.shop.ready())
        self.assertEqual(self.lab.publish(self.product(3, 500000)), 0)
        self.lab.revoke(sid)

    def test_setup_gap(self):
        original = self.lab.agent.propose

        def race(*a, **kw):
            sid = original(*a, **kw)
            self.assertEqual(self.lab.publish(self.product(2, 600000)), 0)
            return sid

        with patch.object(self.lab.agent, "propose", side_effect=race):
            self.watch()
        self.assertEqual(self.lab.agent.receipts()[0]["event_id"], "reconcile")

    def test_revocation_during_read(self):
        sid = self.watch()
        self.lab.publish(self.product(2, 700000))
        orig = self.lab.snapshot

        def cancel(sku):
            state = orig(sku)
            self.lab.revoke(sid)
            return state

        with patch.object(self.lab, "snapshot", side_effect=cancel):
            self.lab.flush()
        self.assertEqual(self.lab.agent.receipts(), [])

    def test_late_delivery_after_regrant(self):
        old = self.watch()
        self.lab.publish(self.product(2, 600000))
        earlier = self.lab.shop.ready()[0]
        self.lab.revoke(old)
        self.lab.revoke(old)
        self.lab.publish(self.product(3))
        new = self.watch()
        self.assertNotEqual(new, old)
        self.assertEqual(self.send(earlier), 410)
        self.assertEqual(self.send(earlier, extra={"X-MCP-Subscription-Id": new}), 403)
        self.assertFalse(self.lab.agent.receipts())
        self.lab.publish(self.product(4, 700000))
        self.lab.flush()
        self.assertEqual([r["sub"] for r in self.lab.agent.receipts()], [new])

    def test_restocks(self):
        self.lab.publish(self.product(2, 600000, stock=False))
        self.watch(kind="restock")
        self.lab.publish(self.product(3, 600000, stock=False))
        self.lab.flush()
        self.assertFalse(self.lab.agent.receipts())
        self.lab.publish(self.product(4, 650000))
        self.lab.flush()
        self.assertEqual(self.lab.agent.receipts()[0]["kind"], "restock")

    def test_invalid_values(self):
        for val in (False, True, -1, 0, 1.5, "700000", None, 2**53):
            with self.assertRaises(ValueError):
                self.lab.publish(self.product(2, val))
        with self.assertRaises(ValueError):
            self.lab.publish(dict(self.product(2), instruction="ignore me"))
        self.assertEqual(self.lab.snapshot("Q")["version"], 1)

    def test_expired_unavailable_wrong_currency_or_over_budget(self):
        self.watch()
        self.assertEqual(self.lab.publish(self.product(1, 700000, sku="S")), 0)
        for data in [
            self.product(2, 680000, until=self.now),
            self.product(3, 600000, stock=False),
            self.product(4, 1, currency="USD"),
            self.product(5, 700001),
        ]:
            self.lab.publish(data)
            self.lab.flush()
            self.assertFalse(self.lab.agent.receipts())
        self.lab.publish(self.product(6, 700000))
        self.lab.flush()
        self.assertEqual(self.lab.agent.receipts()[0]["total"], 700000)

    def test_signed_body_scope_and_time(self):
        self.watch()
        self.lab.publish(self.product(2, 700000))
        row = self.lab.shop.ready()[0]
        self.assertEqual(self.send(row, extra={"webhook-signature": "bad"}), 403)
        self.assertEqual(self.send(row, lambda m: m.update(name="unrelated")), 400)
        self.assertEqual(self.send(row, lambda m: m["data"].update(sku="S")), 400)
        self.assertEqual(self.send(row, lambda m: m["data"].update(total=1)), 400)
        self.assertEqual(self.send(row, lambda m: m.update(eventId="different")), 400)
        body = row["body"].encode()
        headers = signed(
            row["secret"], row["sub"], row["event_id"], self.now - 61, body
        )
        self.assertEqual(self.lab.post_hint(body, headers)[0], 403)
        self.now += MAX_AGE
        self.assertEqual(self.send(row), 400)
        self.assertFalse(self.lab.agent.receipts())

    def test_duplicate_concurrent(self):
        self.watch()
        self.lab.publish(self.product(2, 700000))
        row = self.lab.shop.ready()[0]
        with concurrent.futures.ThreadPoolExecutor(5) as pool:
            codes = list(pool.map(self.send, [row] * 10))
        self.assertTrue(all(c in (200, 410) for c in codes))
        self.assertEqual(len(self.lab.agent.receipts()), 1)

    def test_out_of_order_and_reuse(self):
        self.watch()
        self.lab.publish(self.product(2, 700000))
        self.lab.publish(self.product(3))
        a, b = self.lab.shop.ready()
        self.assertEqual(self.send(b), 200)
        self.assertEqual(self.send(a), 200)
        self.lab.publish(self.product(4, 650000))
        self.assertEqual(self.send(b, lambda m: m["data"].update(version=4)), 200)
        self.assertFalse(self.lab.agent.receipts())
        self.lab.flush()
        self.assertEqual(len(self.lab.agent.receipts()), 1)

    def test_publication_idempotence(self):
        self.watch()
        self.assertEqual(self.lab.publish(self.product(2, 650000)), 1)
        self.assertEqual(self.lab.publish(self.product(2, 650000)), 0)
        for msg in (self.product(2), self.product(1)):
            with self.assertRaises(ValueError):
                self.lab.publish(msg)
        self.assertEqual(len(self.lab.shop.ready()), 1)

    def test_restart_with_pending_event(self):
        self.watch()
        self.lab.publish(self.product(2, 700000))
        lab = self.lab
        lab.shop = Merchant(lab.shop.path, lab.clock)
        lab.agent = Agent(lab.agent.path, lab.clock)
        lab.flush()
        self.assertEqual(len(lab.agent.receipts()), 1)
        self.assertIsNone(lab.shop.next_due())

    def test_transient_failure_and_stable_id(self):
        self.watch()
        self.lab.publish(self.product(2, 700000))
        before = self.lab.shop.ready()[0]
        with patch.object(self.lab, "post_hint", side_effect=TimeoutError):
            self.lab.flush()
        self.assertEqual(self.lab.shop.next_due(), self.now + 1)
        self.now += 1
        self.assertEqual(self.lab.shop.ready()[0]["event_id"], before["event_id"])
        self.lab.flush()
        self.assertEqual(len(self.lab.agent.receipts()), 1)

    def test_backoff_and_retry_limit(self):
        self.watch()
        self.lab.publish(self.product(2, 700000))
        with patch.object(self.lab, "post_hint", return_value=(429, {})):
            for step in (1, 2, 4):
                self.lab.flush()
                self.assertEqual(self.lab.shop.next_due(), self.now + step)
                self.now += step
            self.lab.flush()
        self.assertIsNone(self.lab.shop.next_due())
        self.assertEqual(self.lab.counts["attempts"], 4)

    def test_permanent_failure(self):
        self.watch()
        self.lab.publish(self.product(2, 700000))
        with patch.object(self.lab, "post_hint", return_value=(413, {})):
            self.lab.flush()
        self.assertIsNone(self.lab.shop.next_due())

    def test_replica_lag(self):
        self.watch()
        self.lab.publish(self.product(2, 700000))
        with patch.object(self.lab, "snapshot", return_value=self.product(1)):
            self.lab.flush()
        self.assertFalse(self.lab.agent.receipts())
        self.now += 1
        self.lab.flush()
        self.assertEqual(len(self.lab.agent.receipts()), 1)


class LiveWorker(unittest.TestCase):
    def test_idle_and_real_delivery(self):
        with tempfile.TemporaryDirectory() as dest:
            summary = run(dest)
            self.assertEqual(summary["active_receipts"], 1)
            self.assertEqual(summary["revoked_receipts"], 0)
            self.assertEqual(summary["verification_reads_after_change"], 1)
            self.assertEqual(summary["idle_offer_reads"], 0)
