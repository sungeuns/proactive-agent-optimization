"""The sender, inbox and local retry controller can restart between any two calls."""

import itertools
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import ack


class Receipt(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "s"
        self.dst = Path(tmp.name) / "d"
        self.t = 1900000000000
        self.public = {"origin": ack.c.LAB, "product": [11, "LEAD-B"]}
        self.msg = self.public | {
            "ready": self.t,
            "expires": self.t + 15000,
            "total": 100000,
        }
        self.policy = self.public | {
            "until": self.t // 1000 + 60,
            "interval": 2,
            "attempts": 3,
        }
        self.step("start", self.policy, "sender")
        self.step("start", self.policy, "inbox")
        self.step("queue", self.msg)

    def step(self, cmd, data=None, role=None):
        folder = self.dst if cmd in ("store", "read") or role == "inbox" else self.src
        return ack.handoff(folder, cmd, data, role=role, clock=lambda: self.t)

    def test_no_renewal_on_retry(self):
        msg = self.step("next")
        self.t += 1999
        self.step("queue", self.msg)
        self.assertIsNone(self.step("next"))
        self.t += 1
        self.assertEqual(self.step("next"), msg)
        self.t += 2000
        self.assertEqual(self.step("next"), msg)
        self.t += 2000
        self.step("queue", self.msg)
        self.assertIsNone(self.step("next"))
        reply = self.step("store", msg)
        self.step("ack", reply)
        self.assertEqual(self.step("store", msg), reply)
        self.assertEqual(self.step("read"), self.msg)
        self.assertEqual(self.step("read"), self.msg)

    def test_racing_attempts_and_store(self):
        with ThreadPoolExecutor(8) as pool:
            packets = list(filter(None, pool.map(self.step, ["next"] * 32)))
            self.assertEqual(len(packets), 1)
            replies = list(pool.map(self.step, ["store"] * 20, packets * 20))
            self.assertEqual(replies, [{"stored": packets[0]["tag"]}] * 20)
        self.step("ack", replies[-1])
        self.t += 2000
        self.assertIsNone(self.step("next"))

    def test_replaced_state_is_final(self):
        old = self.step("next")
        reply = self.step("store", old)
        self.t += 1
        newer = self.msg | {"ready": self.t, "total": 102200}
        self.step("queue", newer)
        pkt = self.step("next")
        self.assertNotEqual(pkt["tag"], old["tag"])
        self.step("store", pkt)
        for op, body in [
            ("ack", reply),
            ("queue", self.msg),
            ("store", old),
            ("queue", newer | {"total": 100000}),
            ("store", pkt | {"tag": old["tag"]}),
            ("store", pkt | {"event": newer | {"expires": self.t + 40000}}),
        ]:
            with self.subTest(op=op), self.assertRaises(ValueError):
                self.step(op, body)
        self.assertEqual(self.step("read"), newer)
        self.t += 2000
        self.assertEqual(self.step("next"), pkt)

    def test_invalid_receipts(self):
        tag = ack.memory.current(self.src)["packet"]["tag"]
        body = {"stored": tag}
        with self.assertRaises(ValueError):
            self.step("ack", body)
        self.step("next")
        for bad in [body | {"cart": True}, {"stored": "a"}, {"stored": False}, {}]:
            with self.assertRaises(ValueError):
                self.step("ack", bad)
        self.t += 2000
        self.assertIsNotNone(self.step("next"))

    def test_expiry_and_clock(self):
        pkt = self.step("next")
        reply = self.step("store", pkt)
        self.t = self.msg["expires"]
        self.assertIsNone(self.step("next"))
        self.assertIsNone(self.step("read"))
        for op, body in [("ack", reply), ("store", pkt), ("queue", self.msg)]:
            with self.assertRaises(ValueError):
                self.step(op, body)
        self.t -= 1
        for op in ("next", "read"):
            with self.assertRaises(ValueError):
                self.step(op)
        self.t = self.policy["until"] * 1000
        with self.assertRaises(ValueError):
            self.step("read")
        self.assertEqual(self.step("stop"), {"stopped": True})
        self.assertEqual(self.step("stop", role="inbox"), {"stopped": True})

    def test_failure_before_and_after_replace(self):
        pkt = self.step("next")
        with (
            patch("tools.revisit.os.replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.step("store", pkt)
        self.assertIsNone(self.step("read"))
        with (
            patch("tools.revisit.os.fsync", side_effect=[None, OSError]),
            self.assertRaises(OSError),
        ):
            self.step("store", pkt)
        self.t += 2000
        self.assertEqual(self.step("next"), pkt)
        self.step("ack", self.step("store", pkt))
        self.t += 2000
        self.assertIsNone(self.step("next"))
        self.assertEqual(self.step("read"), self.msg)

    def test_slow_commit_across_expiry(self):
        pkt = self.step("next")
        times = iter([self.t, self.msg["expires"]])
        with self.assertRaises(ValueError):
            ack.handoff(self.dst, "store", pkt, clock=lambda: next(times))
        self.t = self.msg["expires"]
        self.assertIsNone(self.step("read"))

    def test_every_three_try_loss_schedule(self):
        for i, losses in enumerate(
            itertools.product(("forward", "reverse", "ok"), repeat=3)
        ):
            self.t += 1000
            msg = self.msg | {"ready": self.t, "expires": self.t + 8000}
            self.step("queue", msg)
            done = False
            stored = False
            for fault in losses:
                pkt = self.step("next")
                self.t += 2000
                self.assertEqual(pkt is None, done, (i, losses))
                if done or fault == "forward":
                    continue
                receipt = self.step("store", pkt)
                stored = True
                if fault == "ok":
                    self.step("ack", receipt)
                    done = True
            self.assertIsNone(self.step("next"))
            self.assertEqual(self.step("read") == msg, stored)
            self.assertEqual(ack.memory.current(self.src)["settled"], "ok" in losses)
            if i in (6, 13, 20):
                self.policy["until"] = self.t // 1000 + 60
                self.src = self.src.with_name("s" + str(i))
                self.dst = self.dst.with_name("d" + str(i))
                self.step("start", self.policy, "sender")
                self.step("start", self.policy, "inbox")
