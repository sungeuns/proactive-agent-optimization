import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from experiments.recovery_batch import START, measure
from pao.core import LIMIT, Grant, encode
from pao.demo import offer
from pao.http import Lab, _request, bearer


class RecoveryBatch(unittest.TestCase):
    def setUp(self):
        self.now = START
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.open()
        self.addCleanup(lambda: self.host.__exit__())
        self.host.publish(offer(1, until=START + 1000))

    def open(self):
        self.host = Lab(self.temp.name, lambda: self.now, auto=False)
        self.host.__enter__()

    def watch(self, sku="Q", ttl=600):
        sid = self.host.watch(sku, approved=True, ttl=ttl)
        self.host.agent.approve_recovery(sid, approved=True)
        return sid

    def test_single_redemption_and_independent_permissions(self):
        host = self.host
        ordinary = host.watch(approved=True)
        with self.assertRaises(ValueError):
            host.agent.approve_recovery(ordinary, approved=1)
        (member,) = host.watch_group("Q", [Grant(700000, True)])
        with self.assertRaises(ValueError):
            host.agent.approve_recovery(member, approved=True)
        first, second, cancelled, revoked = (self.watch() for _ in range(4))
        self.watch(ttl=1)
        host.agent.cancel_recovery(cancelled)
        host.revoke(revoked)
        self.now += 1
        host.publish(offer(2, 690000, until=START + 1000))
        with ThreadPoolExecutor(3) as workers:
            results = list(workers.map(lambda _: host.recover(), range(3)))
        self.assertEqual(sum(r["claimed"] for r in results), 2)
        self.assertEqual(sum(r["resources"] for r in results), 1)
        self.assertEqual(host.counts["recovery_requests"], 1)
        self.assertCountEqual(
            [r["sub"] for r in host.agent.receipts()], [first, second]
        )
        with self.assertRaises(ValueError):
            host.agent.approve_recovery(cancelled, approved=True)
        host.flush()
        self.assertCountEqual(
            [r["sub"] for r in host.agent.receipts()],
            [first, second, cancelled, ordinary, member],
        )

    def test_missing_extra_duplicate_and_wrong_scope_spend_once(self):
        host = self.host
        host.publish(offer(1, sku="S", until=START + 1000))
        high = offer(2, 690000, until=START + 1000)
        other = dict(high, sku="S")
        for quotes in (
            [high],
            [high, other, other],
            [high, high],
            [high, dict(other, sku="X")],
            [high, dict(other, stock=1)],
            [high, dict(other, merchant="untrusted")],
        ):
            self.watch()
            self.watch("S")
            with patch.object(host.shop, "revisions", return_value=quotes):
                self.assertEqual(host.recover()["failed"], 2)
            self.assertEqual(host.recover()["claimed"], 0)
            self.assertEqual(host.agent.receipts(), [])

    def test_grant_change_before_and_during_io(self):
        host = self.host
        waiting, during, behind = self.watch(), self.watch(), self.watch()
        host.publish(offer(2, 690000, until=START + 1000))
        original = host._revisions
        started = threading.Event()

        def recover():
            started.set()
            return host.recover()

        def change(skus):
            host.revoke(during)
            host.agent.note_change(behind, 3)
            return original(skus)

        with (
            patch.object(host, "_revisions", side_effect=change),
            ThreadPoolExecutor(1) as worker,
        ):
            with host.publication:
                result = worker.submit(recover)
                self.assertTrue(started.wait(2))
                host.revoke(waiting)
            counts = result.result()
        self.assertEqual(
            (counts["claimed"], counts["inactive"], counts["behind"]), (2, 1, 1)
        )
        self.assertEqual(host.agent.receipts(), [])

    def test_waiting_callback_skips_read_after_recovery(self):
        host = self.host
        sid = self.watch()
        host.publish(offer(2, 690000, until=START + 1000))
        before = host.counts["offer_reads"]
        announce, fetch = host.agent.note_change, host._revisions
        waiting = threading.Event()

        def signal(sub, version):
            announce(sub, version)
            waiting.set()

        def overlap(skus):
            nonlocal delivery
            delivery = worker.submit(host.flush)
            self.assertTrue(waiting.wait(2))
            return fetch(skus)

        delivery = None
        with (
            ThreadPoolExecutor(1) as worker,
            patch.object(host.agent, "note_change", side_effect=signal),
            patch.object(host, "_revisions", side_effect=overlap),
        ):
            self.assertEqual(host.recover()["recorded"], 1)
            delivery.result(timeout=3)
        self.assertEqual(host.counts["offer_reads"] - before, 1)
        self.assertEqual([r["sub"] for r in host.agent.receipts()], [sid])

    def test_quote_expires_during_recovery_write(self):
        host = self.host
        sid = self.watch()
        host.publish(offer(2, 690000, until=START + 1))

        def slow_write(evidence):
            self.now = START + 1
            return encode(evidence)

        with patch("pao.core.encode", side_effect=slow_write):
            self.assertEqual(host.recover().get("inactive"), 1)
        self.assertEqual(host.agent.receipts(), [])
        self.assertEqual(host.agent.watch(sid)["version"], 1)
        host.publish(offer(3, 680000, until=START + 1000))
        host.flush()
        self.assertEqual([r["sub"] for r in host.agent.receipts()], [sid])

    def test_partial_commit_restart_keeps_normal_subscription(self):
        host = self.host
        self.watch()
        self.watch()
        host.publish(offer(2, 690000, until=START + 1000))
        decide = host.agent.decide

        def crash(*args):
            decide(*args)
            raise RuntimeError("simulated interruption")

        with (
            patch.object(host.agent, "decide", side_effect=crash),
            self.assertRaises(RuntimeError),
        ):
            host.recover()
        host.__exit__()
        self.open()
        self.assertEqual(len(self.host.agent.receipts()), 1)
        self.assertEqual(self.host.recover()["claimed"], 0)
        self.host.flush()
        self.assertEqual(len(self.host.agent.receipts()), 2)

    def test_authenticated_bounded_transport(self):
        host = self.host

        def send(skus, key):
            return _request(
                host.store,
                "POST",
                "/lab/revisions",
                encode({"skus": skus}),
                bearer(key),
            )[0]

        self.assertEqual(send(["Q"], "other"), 403)
        for bad in [[], ["Q", "Q"], [".."], ["Q", {}], list(map(str, range(101)))]:
            self.assertEqual(send(bad, host.user_key), 400)
        skus = [str(i).zfill(64) for i in range(100)]
        quotes = [offer(LIMIT, LIMIT, sku=sku, until=LIMIT) for sku in skus]
        with patch.object(host.shop, "revisions", return_value=quotes):
            self.assertEqual(len(host._revisions(skus)), 100)
        with (
            patch.object(host.shop, "revisions", return_value=["x" * 32768]),
            self.assertRaises(ValueError),
        ):
            host._revisions(skus)

    def test_more_and_errors_never_renew(self):
        grants = [self.watch() for _ in range(101)]
        host = self.host
        with patch.object(host, "_revisions", side_effect=TimeoutError):
            first = host.recover()
        self.assertEqual(
            first, {"claimed": 100, "resources": 1, "failed": 100, "more": True}
        )
        with self.assertRaises(ValueError):
            host.agent.approve_recovery(grants[0], approved=True)
        self.assertEqual(host.recover()["claimed"], 1)
        self.assertEqual(host.recover()["claimed"], 0)

    def test_ten_distinct_resources_retain_the_same_cost_in_skus(self):
        a, b = measure(10, False), measure(10, True)
        self.assertEqual((a["recovery_http"], b["recovery_http"]), (10, 1))
        self.assertEqual(a["sku_reads"], b["sku_reads"])
        self.assertEqual(a["receipts"], b["receipts"])
