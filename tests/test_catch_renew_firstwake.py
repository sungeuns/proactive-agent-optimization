"""Independent state and corruption checks for the public timer and local quote path."""

import copy
import json
import queue
import unittest

from optional import catch_renew_firstwake as study
from optional import catch_renew_firstwake_phase as phase
from tools import offerwatch_renew_firstwake as pulse


class Pulse(unittest.TestCase):
    def setUp(self):
        self.watch = {
            "enabled": True,
            "prior": 105000,
            "limit": 100000,
            "sku": "item",
            "store": "trial",
        }
        self.quote = {
            "store": "trial",
            "sku": "item",
            "price": 100000,
            "fee": 0,
            "total": 100000,
            "stock": True,
            "quantity": 1,
            "currency": "KRW",
            "checked": 20000,
            "expires": 20100,
            "errors": [],
        }

    def test_measured_interval(self):
        for prior, action in [
            (100001, "candidate"),
            (100000, "observe"),
            (99999, "observe"),
        ]:
            self.assertEqual(
                pulse.transition(self.watch | {"prior": prior}, self.quote, 20000),
                action,
            )
        self.assertEqual(
            pulse.transition(
                self.watch, self.quote | {"fee": 1, "total": 100001}, 20099
            ),
            "observe",
        )
        for t in [19999, 20100, 20101]:
            self.assertEqual(pulse.transition(self.watch, self.quote, t), "hold")
        self.assertEqual(
            pulse.transition(self.watch | {"enabled": False}, self.quote, 20000), "hold"
        )
        for patch in [{"stock": False}, {"stock": 1}, {"errors": ["coupon"]}]:
            self.assertEqual(
                pulse.transition(self.watch, self.quote | patch, 20000), "hold"
            )
        self.assertEqual(
            pulse.transition(self.watch, self.quote | {"expires": 51000}, 50000), "hold"
        )

    def test_mixed_scope_or_invalid_numbers(self):
        for patch in [
            {"store": "two"},
            {"sku": "next"},
            {"fee": -1},
            {"price": True},
            {"total": 99999},
            {"fee": 1},
            {"currency": "USD"},
            {"quantity": True},
            {"quantity": 2},
            {"link": "example"},
            {"expires": "1"},
        ]:
            with self.assertRaises(ValueError):
                pulse.transition(self.watch, self.quote | patch, 20000)

    def test_changes_and_timer(self):
        def msg(seq):
            return {"store": "trial", "seq": seq, "at": 20000}

        for patch in [
            {"store": "unknown"},
            {"seq": True},
            {"seq": 0},
            {"at": 20001},
            {"price": 2},
        ]:
            with self.assertRaises(ValueError):
                pulse.accept(msg(1) | patch, "trial", 0, 20000)
        q = queue.Queue()
        for seq in [1, 1, 3, 2, 4]:
            q.put(msg(seq))
        clock = pulse.clock([19997, 19998, 19999], 30000, "trial", q, now=lambda: 20000)
        events = [next(clock) for _ in range(4)]
        self.assertEqual(
            [e["cause"] for e in events], ["clock", "update", "gap", "update"]
        )
        self.assertEqual([e.get("seq") for e in events], [None, 1, 3, 4])
        self.assertTrue(pulse.merge(events[0], 19990))
        self.assertFalse(pulse.merge(events[1], 19990))
        self.assertTrue(pulse.merge(events[1], 20000))
        self.assertFalse(pulse.merge(events[1], 19150))

    def test_public_schedule(self):
        _, doc = study.live.schedule("UTC", 1900000000000)
        self.assertEqual(len(pulse.alarms(doc, "trial")), 16)
        self.assertEqual(len(pulse.alarms(doc, "trial", backup=True)), 32)
        for bad in [{"delay": -1}, {"backup": 1}, {"delay": False}]:
            with self.assertRaises(ValueError):
                pulse.alarms(doc, "trial", **bad)
        with self.assertRaises(ValueError):
            pulse.alarms(doc, "another")
        self.assertEqual(len(pulse.demo()["checks_ms"]), 2)

    def test_end_is_exclusive_and_new_high_needed(self):
        def run(ticks):
            return phase.simulate(
                11000, {"a": (2000, 4000), "b": (6000, 9000)}, ticks, [], 300
            )

        self.assertEqual(run([2000, 3000, 6000]), (1, 0, 3))
        self.assertEqual(run([2000, 4000, 6000]), (2, 0, 3))
        self.assertEqual(run([3700, 5000, 8700]), (0, 2, 3))


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = study.frozen()

    def test_frozen(self):
        self.assertEqual(study.check()["total"]["json"]["pages"], 2)
        self.assertEqual(
            phase.check()["scenarios"]["90"]["lost"]["2"]["stream"]["runs"], 240
        )
        self.assertEqual(json.loads(study.OUT.read_bytes()), study.summarize(self.raw))

    def test_tampering(self):
        def patch(fn):
            s = copy.deepcopy(self.raw["stores"][0])
            fn(s)
            with self.assertRaises(ValueError):
                study.summarize(self.raw | {"stores": [s, self.raw["stores"][1]]})

        patch(lambda s: s.update(orders=1))
        patch(lambda s: s["cases"][0].update(cut=0))
        patch(lambda s: s["clients"]["html"].update(page="same"))
        patch(lambda s: s["clients"]["mixed"]["frames"][0][1].update(seq=999))
        patch(lambda s: s["clients"]["fast"]["events"][0]["reply"].update(stock=False))
        patch(lambda s: s["logs"]["middle"][0]["raw"][3].append(200))
        patch(
            lambda s: next(
                e for e in s["clients"]["stream"]["events"] if "screen" in e
            )["screen"].update(text="other")
        )
