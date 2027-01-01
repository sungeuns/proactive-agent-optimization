"""Recover missing active entries using only local SQLite and simulated carts."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from tools import lantern_latch_pulse_pace_direct as sparse
from tools import lantern_latch_pulse_tail_device as device
from tools.lantern_latch_pulse_tail import Window

SHOP = "Catalog"
START = {"C": 102000, "B": 102000, "A": 102000}
CAPS = {"A": 100000, "B": 100000}
ROWS = [
    (102000, 102000, 102000),
    (99000, 102000, 97000),
    (99000, 100000, 97000),
    (98000, 100000, 97000),
    (102000, 102000, 102000),
    (98000, 102000, 102000),
]


def frames(depth):
    window = Window(3, depth)
    return {i: window.push(i, prices) for i, prices in enumerate(ROWS, 1)}


def quote(sku, total):
    return {
        "sku": sku,
        "unit": total - 4000,
        "fee": 4000,
        "total": total,
        "currency": "KRW",
        "stock": True,
        "quantity": 1,
        "at": 10500,
        "end": 10800,
        "until": 14000,
    }


class TailDevice(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "watch.db"
        patcher = patch.object(device.p.f, "now", return_value=11000)
        self.clock = patcher.start()
        self.addCleanup(patcher.stop)
        reply = device.enroll(self.path, SHOP, CAPS, 1, 9000, START, 2)
        self.assertEqual(
            reply,
            {"status": "enrolled", "through": 1, "pending": {}, "may_display": False},
        )
        self.raw = frames(2)
        self.emit = Mock(return_value=True)
        self.allowed = Mock(return_value=True)

    def state(self):
        with device.p.locked(self.path, "agent") as state:
            return state

    def read(self, seq):
        body = sparse.stamp(9800 + seq * 100, 13000) + self.raw[seq]
        return device.receive(self.path, SHOP, seq, body)

    def send(self, seq, **changes):
        carts = {
            k: quote(k, total) for k, total in zip("ABC", ROWS[seq - 1], strict=True)
        }
        request = {"series": SHOP, "through": seq, "deadline": 13000, "carts": carts}
        return device.deliver(
            self.path, request | changes, self.emit, allowed=self.allowed
        )

    def test_recover_two_origins_after_loss_and_suppress_repeated_suffixes(self):
        self.assertEqual(self.state()["depth"], 2)
        self.assertEqual(self.state()["keys"], list("ABC"))
        self.assertEqual(self.state()["prices"], {})
        with self.assertRaises(ValueError):
            self.send(1)
        reply = self.read(3)
        self.assertFalse(reply["may_display"])
        self.assertEqual(
            reply["pending"],
            {
                "A": {"origin": 2, "through": 3, "total": 99000},
                "B": {"origin": 3, "through": 3, "total": 100000},
            },
        )
        self.assertEqual(self.state()["prices"], {"A": 99000, "B": 100000})
        self.emit.assert_not_called()
        self.assertEqual(self.send(3)["cards"], [["A", 99000, 2], ["B", 100000, 3]])
        self.emit.assert_called_once_with((("A", 99000), ("B", 100000)), 12100)
        self.assertEqual(self.send(3)["status"], "empty")
        self.assertEqual(self.read(4)["pending"], {})
        self.assertEqual(self.send(4)["status"], "empty")
        self.assertEqual(self.raw[5], b"")
        self.read(6)
        self.assertEqual(self.send(6)["cards"], [["A", 98000, 6]])
        self.assertEqual(self.emit.call_count, 2)

    def test_expired_history_does_not_reconstruct_a_from_initial_state(self):
        # By revision 4 the last above-cap A at 1 has expired. The earlier
        # price still exceeds today's total, but both are under the cap.
        self.assertEqual(
            self.read(4)["pending"], {"B": {"origin": 3, "through": 4, "total": 100000}}
        )
        self.assertEqual(self.send(4)["cards"], [["B", 100000, 3]])

    def test_anchor_is_last_received_even_without_an_accepted_display(self):
        self.read(2)
        self.allowed.return_value = False
        self.assertEqual(self.send(2)["status"], "denied")
        self.allowed.return_value = True
        self.assertEqual(set(self.read(3)["pending"]), {"B"})
        with self.assertRaises(ValueError):
            self.send(2)
        self.assertEqual(self.send(3)["cards"], [["B", 100000, 3]])
        self.emit.assert_called_once()

    def test_existing_entry_at_registration_is_excluded(self):
        other = self.path.with_name("later.db")
        prices = dict(zip("ABC", ROWS[1], strict=True))
        device.enroll(other, SHOP, CAPS, 2, 10000, prices, 2)
        reply = device.receive(other, SHOP, 3, sparse.stamp(10100, 13000) + self.raw[3])
        self.assertEqual(set(reply["pending"]), {"B"})

    def test_malformed_untrusted_or_old_frames_preserve_the_last_pending_claim(self):
        self.read(2)
        before = self.state()
        header = sparse.stamp(10100, 13000)
        for seq, body in (
            (2, header + self.raw[2]),
            (4, header + self.raw[3]),
            (3, b""),
            (3, header),
            (3, header + self.raw[3][:-1]),
            (3, header + self.raw[3] + b"\x00"),
            (3, header + frames(1)[3]),
            (3, header + frames(3)[3]),
            (3, header + b"X" * 500000),
            (3, sparse.stamp(10000, 13000) + self.raw[3]),
            (3, sparse.stamp(11001, 13000) + self.raw[3]),
            (3, sparse.stamp(10100, 11000) + self.raw[3]),
            (3, sparse.encode(3, 10100, 13000, START, START | {"A": 90000})),
        ):
            with self.assertRaises(ValueError):
                device.receive(self.path, SHOP, seq, body)
            self.assertEqual(self.state(), before)
        with self.assertRaises(ValueError):
            device.receive(self.path, "Elsewhere", 3, header + self.raw[3])
        self.assertEqual(self.send(2)["cards"], [["A", 99000, 2]])

    def test_deadline_consent_and_live_cart_still_required_after_recovery(self):
        self.read(3)
        for changed in (
            {"through": 2},
            {"deadline": 13001},
            {"deadline": 12999},
            {"deadline": 13000.0},
            {"series": "Other"},
            {"carts": []},
            {"extra": 1},
        ):
            with self.assertRaises(ValueError):
                self.send(3, **changed)
        self.allowed.return_value = False
        self.assertEqual(self.send(3)["status"], "denied")
        self.allowed.return_value = True
        sold = quote("A", 99000) | {
            "stock": False,
            "quantity": 0,
            "total": None,
            "fee": None,
        }
        self.assertEqual(
            self.send(3, carts={"A": sold, "B": quote("B", 101000)})["status"], "held"
        )
        self.assertEqual(
            self.send(3, carts={"A": quote("A", 99000) | {"until": 11700}})["status"],
            "stale",
        )
        self.clock.return_value = 12100
        self.assertEqual(self.send(3)["status"], "stale")
        self.clock.return_value = 12300
        self.assertEqual(self.send(3)["status"], "expired")
        self.emit.assert_not_called()

    def test_simultaneous_retries_claim_each_product_once(self):
        self.read(3)
        with ThreadPoolExecutor(4) as workers:
            jobs = [
                workers.submit(self.send, 3, carts={"A": quote("A", 99000)})
                for _ in range(5)
            ]
        self.assertEqual(sum(job.result()["status"] == "accepted" for job in jobs), 1)
        self.emit.assert_called_once_with((("A", 99000),), 12100)
        self.assertEqual(set(self.state()["pending"]), {"B"})
        self.emit.return_value = False
        self.assertEqual(self.send(3)["status"], "uncertain")
        self.assertEqual(self.send(3)["status"], "empty")
        self.assertEqual(self.emit.call_count, 2)

    def test_reject_other_database_formats_and_invalid_enrollment(self):
        path = self.path.with_name("other.db")
        for depth in (0, True, 1.0, 33):
            with self.assertRaises(ValueError):
                device.enroll(path, SHOP, CAPS, 1, 9000, START, depth)
            self.assertFalse(path.exists())
        sparse.enroll(path, SHOP, CAPS, 1, 9000, START)
        raw = sparse.encode(2, 10000, 13000, START, START | {"A": 99000})
        sparse.receive(path, SHOP, 2, raw)
        with self.assertRaises(ValueError):
            device.receive(path, SHOP, 3, sparse.stamp(10100, 13000) + self.raw[3])
        self.read(2)
        request = {
            "series": SHOP,
            "through": 2,
            "deadline": 13000,
            "carts": {"A": quote("A", 99000)},
        }
        for mod, filename in ((device, path), (sparse, self.path)):
            with self.assertRaises(ValueError):
                mod.deliver(filename, request, self.emit, allowed=self.allowed)
        self.emit.assert_not_called()

    def test_withdrawal_erases_caps_and_prevents_reactivation(self):
        self.read(3)
        for _ in range(2):
            self.assertEqual(device.p.withdraw(self.path)["status"], "withdrawn")
        self.assertEqual(
            self.send(3), {"status": "withdrawn", "through": 3, "cards": []}
        )
        self.assertEqual(self.read(4)["status"], "withdrawn")
        self.assertEqual(self.state(), {"closed": True, "head": [3]})
        self.emit.assert_not_called()
        self.allowed.assert_not_called()
