"""Exercise only the built-in, ephemeral IPv4 loopback server and temporary stores."""

import json
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from urllib.parse import urlencode

from tools import sub_loop as loop
from tools import sub_page
from tools.sub_demo import record


class LoopSubscriptionTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(TemporaryDirectory()))
        self.site = stack.enter_context(loop.lab(record(1)))
        self.assertEqual(self.site.addr[0], "127.0.0.1")
        self.assertGreater(self.site.addr[1], 0)
        self.db = root / "notice.db"
        self.sub = self.site.client(self.db)

    def start(self):
        self.site.discover(self.sub, "header")
        self.site.request(self.sub)
        self.site.verify(self.sub)
        self.sub.wake.clear()

    def refresh_codes(self):
        return [event[3] for event in self.sub.events if event[0] == "refresh"]

    def wait(self, previous, **opts):
        return loop.wait_update(
            self.site, self.sub, previous, backup_ms=0, cutoff_ms=3000, **opts
        )

    def test_discover_and_catch_up_after_pending_gap(self):
        self.assertEqual(self.site.discover(self.sub, "embedded"), record(1))
        self.assertEqual(self.sub.source, self.site.topic)
        self.site.request(self.sub)
        self.assertEqual(self.sub.events[-1][3], 202)
        self.site.current = record(2)
        self.assertIsNone(self.site.deliver(self.sub))
        self.site.verify(self.sub)
        self.assertEqual(self.sub.read(), record(1))
        self.assertEqual(self.wait(record(1)), record(2))
        self.assertEqual(self.site.refresh(self.sub), record(2))
        self.assertEqual(self.refresh_codes(), [200, 304])

    def test_before_wait_uses_persisted_revision_without_get(self):
        self.start()
        self.assertEqual(self.site.deliver(self.sub, record(3)), 204)
        self.assertTrue(self.sub.wake.is_set())
        reopened = self.site.client(self.db)
        self.assertEqual(reopened.read(), record(3))
        self.assertFalse(reopened.wake.is_set())
        self.assertEqual(
            loop.wait_update(
                self.site, reopened, record(1), backup_ms=0, cutoff_ms=3000
            ),
            record(3),
        )
        self.assertEqual(reopened.events, [])
        self.assertEqual(self.refresh_codes(), [])

    def test_after_backup_push_takes_precedence(self):
        self.start()

        def after():
            self.assertEqual(self.refresh_codes(), [304])
            self.assertEqual(self.site.deliver(self.sub, record(2)), 204)

        self.assertEqual(self.wait(record(1), after_refresh=after), record(2))
        self.assertEqual(self.refresh_codes(), [304])

    def test_push_wakes_an_already_waiting_receiver(self):
        self.start()
        waiting = Event()
        original = self.sub.wake.wait

        def mark_waiting(timeout):
            waiting.set()
            return original(timeout)

        with (
            patch.object(self.sub.wake, "wait", side_effect=mark_waiting),
            ThreadPoolExecutor(1) as pool,
        ):
            task = pool.submit(self.wait, record(1))
            self.assertTrue(waiting.wait(2))
            self.assertEqual(self.refresh_codes(), [304])
            self.assertEqual(self.site.deliver(self.sub, record(2)), 204)
            self.assertEqual(task.result(timeout=3), record(2))
        self.assertEqual(self.refresh_codes(), [304])

    def test_registration_requires_the_discovered_topic_and_callback(self):
        self.site.discover(self.sub, "header")
        correct = {
            "hub.mode": "subscribe",
            "hub.lease_seconds": "300",
            "hub.topic": self.site.pair["self"],
            "hub.secret": self.sub.secret,
            "hub.callback": self.site.base + self.sub.channel,
        }
        for field in ("hub.topic", "hub.callback"):
            body = urlencode(correct | {field: self.site.base + "/unknown"}).encode()
            status, _, _ = self.site.exchange(
                self.sub,
                "wrong_scope",
                self.site.hub,
                body,
                {"Content-Type": loop.FORM},
            )
            self.assertEqual(status, 400)
            self.assertFalse(self.site.pending)
            self.assertFalse(self.site.active)

    def test_wait_timeout_and_budget(self):
        self.start()
        self.assertIsNone(
            loop.wait_update(self.site, self.sub, record(1), backup_ms=0, cutoff_ms=60)
        )
        self.assertEqual(self.refresh_codes(), [304])
        for backup, limit in ((-1, 2), (1, 1), (3, 2), (0, 60001)):
            with self.assertRaises(ValueError):
                loop.wait_update(
                    self.site, self.sub, record(1), backup_ms=backup, cutoff_ms=limit
                )
        self.assertEqual(self.refresh_codes(), [304])

    def test_prior_duplicate_and_conflicting_revisions(self):
        self.start()
        self.assertEqual(self.site.deliver(self.sub, record(2)), 204)
        self.sub.wake.clear()
        for old in (record(1), record(2)):
            self.assertEqual(self.site.deliver(self.sub, old), 204)
        conflict = record(2)
        conflict[2]["shipping"] += 1
        self.assertEqual(self.site.deliver(self.sub, conflict), 400)
        self.assertFalse(self.sub.wake.is_set())
        self.assertEqual(self.sub.read(), record(2))
        self.assertEqual(self.site.refresh(self.sub), record(2))
        self.assertEqual(self.refresh_codes(), [200])

    def test_untrusted_payload_and_transient_failure(self):
        self.start()
        self.site.current = record(2)
        self.assertEqual(self.site.deliver(self.sub, invalid=True), 204)
        status, _, _ = self.site.exchange(
            self.sub,
            "unsigned",
            self.sub.channel,
            sub_page.render(record(2)).encode(),
            {"Content-Type": loop.TYPE},
        )
        self.assertEqual(status, 204)
        self.sub.fail = True
        self.assertEqual(self.site.deliver(self.sub), 503)
        self.assertFalse(self.sub.wake.is_set())
        self.assertEqual(self.sub.read(), record(1))
        self.assertEqual(self.site.deliver(self.sub), 204)
        self.assertEqual(self.sub.read(), record(2))

    def test_rejected_and_canceled_lease(self):
        self.site.discover(self.sub, "header")
        self.site.request(self.sub)
        self.site.verify(self.sub, deny=True)
        self.assertIsNone(self.sub.pending)
        self.assertEqual(self.sub.until, 0)
        self.assertIsNone(self.site.deliver(self.sub, record(2)))
        self.site.request(self.sub)
        self.site.verify(self.sub)
        self.site.request(self.sub, "unsubscribe")
        self.site.verify(self.sub)
        self.assertTrue(self.sub.closed)
        self.assertIsNone(self.site.deliver(self.sub, record(2)))
        self.assertIsNone(self.wait(record(1)))
        self.assertEqual(self.refresh_codes(), [])
        with self.assertRaises(ValueError):
            self.site.request(self.sub)

    def test_exact_expiry_and_new_registration(self):
        self.site.discover(self.sub, "header")
        start = self.site.zero + 100
        with patch.object(loop, "now", return_value=start):
            self.site.request(self.sub)
            self.site.verify(self.sub, lease=2)
        self.assertEqual(self.sub.until, start + 2000)
        with patch.object(loop, "now", return_value=start + 2000):
            self.assertIsNone(self.site.deliver(self.sub, record(2)))
            code, _, _ = self.site.exchange(
                self.sub, "expired", self.sub.channel, b"old"
            )
            self.assertEqual(code, 410)
            self.assertEqual(self.sub.read(), record(1))
            self.site.request(self.sub)
            self.site.verify(self.sub, lease=5)
            self.assertEqual(self.sub.until, start + 7000)
            self.assertEqual(self.site.deliver(self.sub, record(2)), 204)

    def test_scope_of_discovery_verification_and_content(self):
        self.site.discover(self.sub, "plain")
        with self.assertRaises(ValueError):
            self.site.request(self.sub)
        self.site.discover(self.sub, "header")
        self.site.request(self.sub)
        query = urlencode(
            {
                "hub.mode": "subscribe",
                "hub.topic": self.site.base + "/other",
                "hub.challenge": "demo",
                "hub.lease_seconds": "10",
            }
        )
        status, _, _ = self.site.exchange(
            self.sub, "different_topic", self.sub.channel + "?" + query
        )
        self.assertEqual(status, 404)
        self.assertEqual(self.sub.pending, "subscribe")
        self.site.verify(self.sub)
        other_sku = record(2)
        other_sku[2]["sku"] = "OTHER"
        for mismatch in (("OTHER", 2, record(2)[2]), other_sku):
            self.assertEqual(self.site.deliver(self.sub, mismatch), 400)
            with self.assertRaises(ValueError):
                self.wait(mismatch)
        self.assertEqual(self.sub.read(), record(1))
        self.assertEqual(self.refresh_codes(), [])


class SubDemoTests(unittest.TestCase):
    def test_module(self):
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "tools.sub_demo"],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            stdout=subprocess.PIPE,
            timeout=20,
        )
        report = json.loads(completed.stdout)
        self.assertIs(report["loopback_only"], True)
        self.assertEqual(set(report["exercise"]), {"header", "embedded"})
        for lane in report["exercise"].values():
            self.assertIs(lane["unsubscribed"], True)
            self.assertEqual(lane["requests"], 13)
            self.assertEqual(
                [(x["step"], x["revision"], x["estimate"]) for x in lane["observed"]],
                [
                    ("confirmed_without_catch_up", 1, None),
                    ("caught_up", 2, 95000),
                    ("delivery_removed", 3, None),
                    ("renewed_and_replayed", 4, 95000),
                ],
            )
