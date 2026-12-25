"""Reproductions from the fresh 0.3 archive and boundary controls."""

import tempfile
import unittest
from unittest.mock import patch

from pao.core import Merchant, iso
from pao.demo import offer
from pao.http import LEASE_CAP, Lab, _request


class QuoteContract(unittest.TestCase):
    def setUp(self):
        self.start = self.now = 1800000000
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.lab = Lab(root.name, clock=lambda: self.now, auto=False)
        self.lab.__enter__()
        self.addCleanup(self.lab.__exit__)

    def compare(self, sku, expected):
        code, data = _request(self.lab.store, "GET", "/offers/" + sku)
        self.assertEqual(code, 200 if expected else 404)
        if expected:
            self.assertEqual(data, expected)
        else:
            self.assertNotIn("total", data)
        for modern in (False, True):
            m = self.lab.rpc(
                "tools/call",
                {"name": "get_offer", "arguments": {"sku": sku}},
                modern=modern,
            )
            self.assertEqual(m["isError"], expected is None)
            self.assertEqual(m.get("structuredContent"), expected)

    def test_agree_across_expiry_and_regional_limits(self):
        self.compare("Q", None)
        for rev, currency in enumerate(["KRW", "USD", "KRW"], 1):
            value = offer(
                rev, 700000, until=self.now + 1, currency=currency, stock=rev != 3
            )
            self.lab.publish(value)
            self.compare("Q", value if currency == "KRW" else None)
            self.now += 1
            self.compare("Q", None)
            self.assertEqual(self.lab.snapshot("Q"), value)
            self.assertEqual(
                _request(self.lab.store, "GET", "/lab/revisions/Q")[0], 403
            )

    def test_unavailable_revision_advances_without_public_price(self):
        self.lab.publish(offer(1, until=self.now + 60))
        sid = self.lab.watch(approved=True)
        for v, kw in [
            (2, {"until": self.now}),
            (3, {"currency": "USD", "until": self.now + 60}),
        ]:
            self.lab.publish(offer(v, 600000, **kw))
            self.lab.flush()
            self.assertEqual(self.lab.agent.watch(sid)["version"], v)
            self.assertFalse(self.lab.agent.receipts())
            self.compare("Q", None)
        self.lab.publish(offer(4, 610000, until=self.now + 60))
        self.lab.flush()
        self.assertEqual([r["version"] for r in self.lab.agent.receipts()], [4])

    def wait_during_verification(self, delay):
        real = self.lab.verify_callback

        def slowed(*args):
            real(*args)
            self.now += delay

        return patch.object(self.lab, "verify_callback", side_effect=slowed)

    def test_slow_verification_and_old_refresh_cannot_extend_permission(self):
        lab = self.lab
        lab.publish(offer(1, until=self.start + 300))
        with self.wait_during_verification(1):
            sid = lab.watch(approved=True, ttl=60)
        params = lab.params(sid)
        for modern in (False, True):
            self.now += 5
            response = lab.rpc("events/subscribe", params, modern=modern)
            self.assertEqual(response["refreshBefore"], iso(self.start + 60))
        self.now = self.start + 60
        self.assertEqual(lab.publish(offer(2, 650000, until=self.start + 300)), 0)
        lab.flush()
        self.assertEqual(lab.counts["attempts"], 0)
        self.assertFalse(lab.agent.receipts())

    def test_relative_ttl_starts_before_verification(self):
        lab = self.lab
        lab.publish(offer(1, until=self.now + 300))
        sid = lab.watch(approved=True, ttl=100)
        params = lab.params(sid)
        params.pop("_meta")
        params["ttlMs"] = 3000
        with self.wait_during_verification(1):
            result = lab.rpc("events/subscribe", params)
        self.assertEqual(result["refreshBefore"], iso(self.start + 3))

    def test_lease_can_expire_during_registration(self):
        self.lab.publish(offer(1, until=self.now + 300))
        with self.wait_during_verification(2), self.assertRaises(ValueError):
            self.lab.watch(approved=True, ttl=2)
        with self.lab.shop.transaction() as db:
            self.assertEqual(
                db.execute(
                    "select count(*) from subscriptions where live=1"
                ).fetchone()[0],
                0,
            )

    def test_reject_invalid_lease_cap(self):
        self.lab.publish(offer(1, until=self.now + 300))
        sid = self.lab.watch(approved=True, ttl=60)
        for value in (True, 0, self.now, 1.5, None, "bad"):
            p = self.lab.params(sid)
            p["_meta"][LEASE_CAP] = value
            with self.assertRaises(ValueError):
                self.lab.rpc("events/subscribe", p)
        self.assertEqual(self.lab.counts["verified"], 1)

    def test_refresh_without_meta_or_with_later_cap_after_restart(self):
        lab = self.lab
        lab.publish(offer(1, until=self.start + 300))
        sid = lab.watch(approved=True, ttl=60)
        old = lab.params(sid)
        old.pop("_meta")
        self.now += 10
        lab.shop = Merchant(lab.shop.path, lab.clock)
        for modern in (True, False):
            for params in (old, {**old, "_meta": {LEASE_CAP: self.start + 90}}):
                result = lab.rpc("events/subscribe", params, modern=modern)
                self.assertEqual(result["refreshBefore"], iso(self.start + 60))
        self.now = self.start + 60
        self.assertEqual(lab.publish(offer(2, 650000, until=self.start + 300)), 0)
        lab.flush()
        self.assertEqual(lab.counts["attempts"], 0)

    def test_legacy_short_lease_renews_within_grant(self):
        lab = self.lab
        q = offer(1, until=self.start + 300)
        lab.publish(q)
        sid = lab.agent.propose(
            q,
            lab.callback,
            approved=True,
            ceiling=700000,
            kind="price",
            expires=self.start + 60,
        )
        params = lab.params(sid)
        params.pop("_meta")
        params["ttlMs"] = 10000
        for delta in (0, 5):
            self.now = self.start + delta
            result = lab.rpc("events/subscribe", params)
            self.assertEqual(result["refreshBefore"], iso(self.now + 10))
