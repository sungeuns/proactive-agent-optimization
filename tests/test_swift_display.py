"""Use measured cart receipts and deterministic display callbacks."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

from optional import swift_check as audit
from tools.swift_display import Gate


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.row = audit.record("r900")
        self.receipt = self.row["lanes"]["batch"]["checks"][-1]
        self.wall = self.receipt["at"]
        self.mono = 0
        self.policy = audit.lab.wire.grant(self.row["epoch"], "save")
        self.sent = []
        self.closed = []
        self.gate = self.new()
        self.mark = self.gate.start()
        self.wall = self.receipt["checked"] + 1

    def new(self):
        return Gate(self.policy, clock=lambda: self.wall, mono=lambda: self.mono)

    def send(self, payload):
        self.sent.append(payload)
        return 17

    def show(self):
        return self.gate.show(self.mark, self.receipt, self.send, self.closed.append)

    def test_projection(self):
        self.assertTrue(self.show())
        (payload,) = self.sent
        self.assertEqual(payload["basis"], "cart_response")
        self.assertEqual(payload["total"], 100000)
        self.assertEqual(payload["as_of_s"], self.receipt["proof"]["read"])
        self.assertEqual(payload["hide_by"] - self.wall, payload["timeout_ms"])
        self.assertGreaterEqual(payload["timeout_ms"], 3000)
        self.assertFalse(self.show())
        self.gate.invalidate()
        self.gate.invalidate()
        self.assertEqual(self.closed, [17])

    def test_wall_and_monotonic(self):
        self.assertTrue(self.show())
        limit = self.sent[0]["timeout_ms"]
        self.wall -= 12000
        self.mono = limit - 1
        self.gate.poll()
        self.assertEqual(self.closed, [])
        self.mono += 1
        self.gate.poll()
        self.gate.poll()
        self.assertEqual(self.closed, [17])

    def test_deadline(self):
        self.assertTrue(self.show())
        self.wall = self.sent[0]["hide_by"]
        self.gate.poll()
        self.assertEqual(self.closed, [17])

    def test_delayed(self):
        self.wall = self.receipt["alerts"][0]["hide_by"] - 2999
        self.assertFalse(self.show())
        self.assertFalse(self.sent)

    def test_invalidated(self):
        self.assertFalse(
            self.gate.show(
                self.new().start(), self.receipt, self.send, self.closed.append
            )
        )
        self.gate.invalidate()
        self.assertFalse(self.show())
        with self.assertRaises(ValueError):
            self.gate.start()
        self.assertFalse(self.sent)

    def test_revoke_during_send(self):
        def send(payload):
            self.gate.invalidate()
            return self.send(payload)

        self.assertFalse(
            self.gate.show(self.mark, self.receipt, send, self.closed.append)
        )
        self.assertEqual(self.closed, [17])
        self.assertFalse(self.show())

    def test_concurrent(self):
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(lambda _: self.show(), range(16))), 1)
            list(pool.map(lambda _: self.gate.invalidate(), range(16)))
        self.assertEqual(self.closed, [17])
        self.assertEqual(len(self.sent), 1)

    def test_changed_or_incomplete(self):
        valid = deepcopy(self.receipt)
        for mutate in (
            lambda d: d["alerts"][0].update(sku="OTHER"),
            lambda d: d["alerts"][0].update(hide_by=self.wall + 100000),
            lambda d: d["proof"].update(product=12),
            lambda d: d["proof"].update(unit=97501),
            lambda d: d.update(subcodes=[200, 400]),
            lambda d: d.update(values=[97500, 2500, 0, 100001]),
            lambda d: d.update(state="short"),
            lambda d: d.pop("private"),
        ):
            self.wall = valid["at"]
            self.gate = self.new()
            self.mark = self.gate.start()
            self.wall = valid["checked"]
            self.receipt = deepcopy(valid)
            mutate(self.receipt)
            self.assertFalse(self.show())
        self.assertFalse(self.sent)
