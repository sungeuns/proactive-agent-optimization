"""An older signed event cannot authorize a price superseded by a newer hint."""

import json
import tempfile
import unittest
from unittest.mock import patch

from pao.core import Agent
from pao.demo import offer
from pao.http import Lab, signed

T = 1800000000


class VersionOrder(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        lab = self.lab = Lab(root.name, clock=lambda: T, auto=False)
        lab.__enter__()
        self.addCleanup(lab.__exit__)
        lab.publish(offer(1, until=T + 900))
        self.sid = lab.watch(approved=True)
        self.old = offer(2, 650000, until=T + 900)
        lab.publish(self.old)
        lab.publish(offer(4, 850000, until=T + 900))
        self.rows = {
            json.loads(r["body"])["data"]["version"]: r for r in lab.shop.ready()
        }

    def deliver(self, version, valid=True):
        row = self.rows[version]
        body = row["body"].encode()
        headers = signed(row["secret"], self.sid, row["event_id"], T, body)
        if not valid:
            headers["webhook-signature"] = "invalid"
        return self.lab.post_hint(body, headers)[0]

    def test_lag_then_restart_then_delayed_lower_version(self):
        lab = self.lab
        with patch.object(lab, "snapshot", return_value=self.old):
            self.assertEqual(self.deliver(4), 503)
            lab.agent = Agent(lab.agent.path, lab.clock)
            self.assertEqual(self.deliver(2), 503)
            self.assertEqual(lab.agent.receipts(), [])
            self.assertEqual(lab.agent.watch(self.sid)["version"], 1)
        # Catch-up to the current, ineligible quote consumes no watch.
        self.assertEqual(self.deliver(4), 200)
        self.assertEqual(lab.agent.watch(self.sid)["version"], 4)
        self.assertEqual(self.deliver(2), 200)
        self.assertEqual(lab.agent.receipts(), [])
        lab.publish(offer(5, 660000, until=T + 900))
        lab.flush()
        self.assertEqual([r["version"] for r in lab.agent.receipts()], [5])

    def test_quote_read_error_does_not_forget_announced_version(self):
        with patch.object(self.lab, "snapshot", side_effect=ConnectionError):
            self.assertEqual(self.deliver(4), 503)
        with patch.object(self.lab, "snapshot", return_value=self.old):
            self.assertEqual(self.deliver(2), 503)
        self.assertEqual(self.lab.agent.receipts(), [])

    def test_authenticated_higher_hint_during_read(self):
        def intervening(sku):
            self.lab.agent.note_change(self.sid, 4)
            return self.old

        with patch.object(self.lab, "snapshot", side_effect=intervening):
            self.assertEqual(self.deliver(2), 503)
        self.assertEqual(self.lab.agent.receipts(), [])

    def test_untrusted_hint_cannot_set_minimum(self):
        self.assertEqual(self.deliver(4, False), 403)
        with self.lab.agent.transaction() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM announced").fetchone()[0], 0
            )

    def test_reconnect_read_cannot_bypass_minimum_or_affect_other_watch(self):
        self.lab.agent.note_change(self.sid, 4)
        other = self.lab.watch(approved=True)
        with self.lab.agent.transaction() as db:
            self.assertEqual(
                [tuple(r) for r in db.execute("SELECT sub,version FROM announced")],
                [(self.sid, 4)],
            )
        self.assertEqual(
            self.lab.agent.decide(self.sid, self.old, 1, "reconnect"), "behind"
        )
        self.assertEqual(self.lab.agent.watch(other)["state"], "active")
        self.assertEqual(self.lab.agent.receipts(), [])
