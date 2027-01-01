"""A group shares transport and quote, never an individual decision."""

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from experiments.fanout import START, measure
from pao.core import Grant, encode
from pao.demo import offer as demo_offer
from pao.http import Lab, signed


def offer(*args, until=START + 600, **kwargs):
    return demo_offer(*args, until=until, **kwargs)


class Fanout(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = START
        self.grants = [Grant(700000, True), Grant(650000, True)]
        self.open()
        self.addCleanup(lambda: self.lab.__exit__())
        self.lab.publish(offer(1, until=START + 600))

    def open(self):
        self.lab = Lab(self.temp.name, lambda: self.now, auto=False)
        self.lab.__enter__()

    def restart(self):
        self.lab.__exit__()
        self.open()

    def deliveries(self):
        return {r["sub"]: r["version"] for r in self.lab.agent.receipts()}

    def post(self, item):
        body = item["body"].encode()
        headers = signed(item["secret"], item["sub"], item["event_id"], self.now, body)
        return self.lab.post_hint(body, headers)[0]

    def test_fixed_context_and_independent_approvals(self):
        for bad in [[], [Grant(700000, 1)], [Grant(700000, False)], self.grants * 501]:
            with self.assertRaises(ValueError):
                self.lab.watch_group("Q", bad)
        self.assertEqual(self.lab.counts["offer_reads"], 0)
        with self.assertRaises(ValueError):
            self.lab.watch_group("Q", self.grants + [Grant(1000000, True)])
        self.assertEqual(self.lab.counts["verified"], 0)
        first, second = self.lab.watch_group("Q", self.grants)
        with self.assertRaises(KeyError):
            self.lab.agent.watch(first)
        self.assertEqual(self.lab.publish(offer(2, 650000, sku="S")), 0)
        self.assertEqual(self.lab.publish(offer(2, 690000)), 1)
        (item,) = self.lab.shop.ready()
        self.assertFalse(
            set(self.lab.params(item["sub"])["arguments"]) - {"sku", "grant"}
        )
        self.assertEqual(
            json.loads(item["body"])["data"],
            {"merchant": "demo", "sku": "Q", "version": 2},
        )
        self.lab.flush()
        self.assertEqual(self.deliveries(), {first: 2})
        self.restart()
        self.lab.publish(offer(3, 650000, currency="USD"))
        self.lab.flush()
        self.lab.publish(offer(4, 650000, stock=False))
        self.lab.flush()
        self.lab.publish(offer(5, 650000, until=START))
        self.lab.flush()
        self.assertEqual(self.deliveries(), {first: 2})
        self.lab.publish(offer(6, 650000))
        self.lab.flush()
        self.assertEqual(self.deliveries(), {first: 2, second: 6})
        before = self.lab.counts["offer_reads"]
        self.lab.publish(offer(7, 600000))
        self.lab.flush()
        self.assertEqual(self.lab.counts["offer_reads"], before)

    def test_late_withdrawal_and_last_member_retry(self):
        first, second = self.lab.watch_group("Q", self.grants)
        self.lab.publish(offer(2, 690000))
        read = self.lab.snapshot

        def withdraw_during_read(sku):
            self.lab.withdraw(first)
            return read(sku)

        with patch.object(self.lab, "snapshot", side_effect=withdraw_during_read):
            self.lab.flush()
        self.assertEqual(self.deliveries(), {})
        self.assertEqual(self.lab.publish(offer(3, 640000)), 1)
        with (
            patch.object(self.lab, "rpc", side_effect=ConnectionError),
            self.assertRaises(ConnectionError),
        ):
            self.lab.withdraw(second)
        self.restart()
        self.lab.withdraw(second)
        self.lab.flush()
        self.assertEqual(self.deliveries(), {})
        self.assertEqual(self.lab.publish(offer(4, 640000)), 0)

    def test_rollback_then_retry_after_restart(self):
        first, second = self.lab.watch_group("Q", self.grants)
        self.lab.publish(offer(2, 630000))
        (item,) = self.lab.shop.ready()
        # Interrupt serialization for the second recipient after inserting the first.
        calls = []

        def interrupt(evidence):
            calls.append(evidence)
            if len(calls) == 2:
                raise sqlite3.OperationalError("interrupted")
            return encode(evidence)

        with patch("pao.core.encode", side_effect=interrupt):
            self.assertEqual(self.post(item), 503)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.deliveries(), {})
        self.assertEqual(self.lab.agent.watch(item["sub"])["version"], 1)
        self.restart()
        with ThreadPoolExecutor(4) as workers:
            self.assertEqual(list(workers.map(self.post, [item] * 4)), [200] * 4)
        self.assertEqual(self.lab.counts["offer_reads"], 1)
        self.assertEqual(self.deliveries(), {first: 2, second: 2})

    def test_pending_setup_restart_fails_closed(self):
        agent = self.lab.agent
        sid, _ = agent.propose_group(
            self.lab.snapshot("Q"), self.lab.callback, START + 60, self.grants
        )
        self.lab.rpc("events/subscribe", self.lab.params(sid))
        self.assertEqual(self.lab.publish(offer(2, 630000)), 1)
        self.restart()
        self.assertEqual(self.lab.agent.watch(sid)["state"], "revoked")
        self.assertEqual(self.lab.publish(offer(3, 630000)), 0)
        self.lab.flush()
        self.assertEqual(self.deliveries(), {})

    def test_crossing_quote_deadline_rolls_back_every_member(self):
        members = self.lab.watch_group("Q", self.grants)
        self.lab.publish(offer(2, 630000, until=START + 1))

        def slow_write(evidence):
            self.now = START + 1
            return encode(evidence)

        with patch("pao.core.encode", side_effect=slow_write):
            self.lab.flush()
        self.assertEqual(self.deliveries(), {})
        self.lab.publish(offer(3, 640000))
        self.lab.flush()
        self.assertEqual(self.deliveries(), dict.fromkeys(members, 3))

    def test_activation_reconciles_change_before_first_callback(self):
        subscribe = self.lab.rpc

        def changed(method, params):
            result = subscribe(method, params)
            self.lab.publish(offer(2, 660000))
            return result

        with patch.object(self.lab, "rpc", side_effect=changed):
            first, second = self.lab.watch_group("Q", self.grants)
        self.assertEqual(self.deliveries(), {first: 2})
        self.lab.flush()
        self.lab.publish(offer(3, 650000))
        self.lab.flush()
        self.assertEqual(self.deliveries(), {first: 2, second: 3})

    def test_newer_signed_floor_during_read_and_restart(self):
        self.lab.watch_group("Q", self.grants)
        old = offer(2, 640000)
        self.lab.publish(old)
        self.lab.publish(offer(3, 740000))
        first, latest = self.lab.shop.ready()

        def lag(sku):
            self.lab.agent.note_change(first["sub"], 3)
            return old

        with patch.object(self.lab, "snapshot", side_effect=lag):
            self.assertEqual(self.post(first), 503)
        self.restart()
        with patch.object(self.lab, "snapshot", return_value=old):
            self.assertEqual(self.post(first), 503)
        self.assertEqual(self.post(latest), 200)
        self.assertEqual(self.post(first), 200)
        self.assertEqual(self.deliveries(), {})

    def test_restock_and_exact_expiry(self):
        self.lab.publish(offer(2, 680000, stock=False))
        one, two = self.lab.watch_group(
            "Q", [Grant(700000, True, "restock"), self.grants[1]], ttl=60
        )
        self.lab.publish(offer(3, 670000))
        self.lab.flush()
        self.assertEqual(self.deliveries(), {one: 3})
        self.lab.publish(offer(4, 650000))
        self.now += 60
        self.lab.flush()
        self.assertNotIn(two, self.deliveries())

    def test_matched_http_and_distinct_control(self):
        shared = measure([10])
        self.assertEqual(shared["callback_factor"], 10)
        self.assertEqual(shared["change_read_factor"], 9)
        separate = measure([1] * 3)
        self.assertEqual(separate["individual"], separate["shared"])
