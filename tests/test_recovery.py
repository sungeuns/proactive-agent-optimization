"""Regression checks for independent review findings."""

import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from pao.demo import offer
from pao.http import Lab


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name

    def test_real_restart_registration_retry_and_revocation(self):
        with Lab(self.folder, auto=False) as lab:
            lab.publish(offer(1))
            keep = lab.watch(approved=True)
            cancel = lab.watch(approved=True)
            lab.publish(offer(2, 650000))
            address = lab.callback
        with Lab(self.folder, auto=False) as other:
            self.assertEqual(other.callback, address)
            self.assertEqual(
                other.rpc("events/subscribe", other.params(keep))["id"], keep
            )
            other.revoke(cancel)
            self.assertEqual(len(other.shop.ready()), 1)
            other.flush()
            self.assertEqual([r["sub"] for r in other.agent.receipts()], [keep])
            other.revoke(keep)
            self.assertEqual(other.publish(offer(3, 640000)), 0)

    def test_same_public_receipt_for_silent_and_recorded(self):
        with Lab(self.folder, auto=False) as lab:
            lab.publish(offer(1))
            lab.watch(approved=True, ceiling=500000)
            lab.watch(approved=True)
            lab.publish(offer(2, 650000))
            replies = []
            send = lab.post_hint

            def record(*args):
                replies.append(send(*args))
                return replies[-1]

            with patch.object(lab, "post_hint", side_effect=record):
                lab.flush()
            self.assertEqual(len(lab.agent.receipts()), 1)
            self.assertEqual(replies, [(200, {}), (200, {})])

    def test_response_lost_after_commit(self):
        t = [int(time.time())]
        with Lab(self.folder, clock=lambda: t[0], auto=False) as lab:
            lab.publish(offer(1))
            lab.watch(approved=True)
            lab.publish(offer(2, 700000))
            send = lab.post_hint

            def timeout(*args):
                self.assertEqual(send(*args)[0], 200)
                raise TimeoutError

            with patch.object(lab, "post_hint", side_effect=timeout):
                lab.flush()
            self.assertEqual(lab.shop.next_due(), t[0] + 1)
            t[0] += 1
            lab.flush()
            self.assertEqual(lab.counts["attempts"], 2)
            self.assertIsNone(lab.shop.next_due())
            self.assertEqual(len(lab.agent.receipts()), 1)

    def test_failed_registration_creates_no_receipt(self):
        with Lab(self.folder, auto=False) as lab:
            lab.publish(offer(1))
            read = lab.snapshot
            seen = []

            def race(sku):
                seen.append(sku)
                if len(seen) == 2:
                    # Update was queued after the baseline but before the setup check.
                    self.assertEqual(lab.shop.change(offer(2, 600000)), 1)
                    lab.flush()
                    raise TimeoutError
                return read(sku)

            with (
                patch.object(lab, "snapshot", side_effect=race),
                self.assertRaises(TimeoutError),
            ):
                lab.watch(approved=True)
            self.assertFalse(lab.agent.receipts())
            self.assertFalse(lab.shop.ready())

    def test_publish_cannot_interleave_with_local_commit(self):
        with Lab(self.folder, auto=False) as lab, ThreadPoolExecutor(2) as pool:
            lab.publish(offer(1))
            lab.watch(approved=True)
            lab.publish(offer(2, 700000))
            at_read, release = threading.Event(), threading.Event()
            read = lab.snapshot

            def wait(sku):
                snapshot = read(sku)
                at_read.set()
                if not release.wait(3):
                    raise TimeoutError
                return snapshot

            with patch.object(lab, "snapshot", side_effect=wait):
                delivery = pool.submit(lab.flush)
                self.assertTrue(at_read.wait(2))
                publish = pool.submit(lab.publish, offer(3, 600000, stock=False))
                try:
                    self.assertTrue(lab.publication.locked())
                    self.assertEqual(lab.shop.read("Q")["version"], 2)
                finally:
                    release.set()
                delivery.result(timeout=3)
                publish.result(timeout=3)
            self.assertEqual(lab.agent.receipts()[0]["version"], 2)
            self.assertEqual(lab.shop.read("Q")["version"], 3)

    def test_worker_recovers_transient_storage_fault(self):
        lab = Lab(self.folder)
        ready = lab.shop.ready
        attempts = []

        def busy_once():
            attempts.append(True)
            if len(attempts) == 1:
                raise sqlite3.OperationalError("database busy")
            return ready()

        with patch.object(lab.shop, "ready", side_effect=busy_once), lab:
            lab.publish(offer(1))
            lab.watch(approved=True)
            lab.publish(offer(2, 700000))
            end = time.monotonic() + 3
            while not lab.agent.receipts() and time.monotonic() < end:
                time.sleep(0.01)
            self.assertEqual(lab.counts["storage_retries"], 1)
            self.assertEqual(len(lab.agent.receipts()), 1)
