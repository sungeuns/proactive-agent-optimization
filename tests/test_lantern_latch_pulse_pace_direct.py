"""Offline sparse price-frame and private cart handoff checks."""

import random
import struct
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from tools import lantern_latch_pulse_pace_direct as direct

MAX = 10**12 - 1
SHOP = "Local"
PRICES = {"C": 104000, "B": 102000, "A": 101000}
NOW = {"A": 99000, "B": 100000, "C": 94000}
CAPS = {"A": 100000, "B": 100000}


def quote(sku, total):
    return {
        "sku": sku,
        "unit": total - 4000,
        "fee": 4000,
        "total": total,
        "stock": True,
        "quantity": 1,
        "currency": "KRW",
        "at": 10500,
        "end": 10800,
        "until": 14000,
    }


class PublicFrames(unittest.TestCase):
    def test_price_only_control_varints_and_order(self):
        raw = direct.totals(128, (1, 127, 128, 16383, 16384))
        self.assertEqual(raw, bytes.fromhex("54 8001 01 7f 8001 ff7f 808001"))
        keys = list("ABCDE")
        self.assertEqual(
            direct.unpack(128, keys, raw),
            dict(zip(keys, [1, 127, 128, 16383, 16384], strict=True)),
        )
        for bad in (
            *[raw[:n] for n in range(len(raw))],
            raw + b"\x01",
            b"T\x81\x00" + raw[3:],
            b"T\x80\x81\x00" + raw[3:],
            raw[:3] + b"\x00" + raw[4:],
            raw[:3] + b"\x81\x00" + raw[4:],
            b"R" + raw[1:],
            bytearray(raw),
        ):
            with self.assertRaises(ValueError):
                direct.unpack(128, keys, bad)
        for seq, order in (
            (127, keys),
            (True, keys),
            (128, list("ABCDA")),
            (128, list("ABCDa")),
            (128, []),
        ):
            with self.assertRaises(ValueError):
                direct.unpack(seq, order, raw)
        for seq, values in (
            (True, [1]),
            (0, [1]),
            (1, []),
            (1, [True]),
            (1, [0]),
            (1, [MAX + 1]),
            (1, [1] * 2001),
        ):
            with self.assertRaises(ValueError):
                direct.totals(seq, values)

    def test_drop_positions_follow_sorted_skus_and_inclusive_lower_bound(self):
        old = {"C": 6, "B": 5, "A": 8}
        new = {"A": 2, "C": 4, "B": 7}
        body = direct.encode(2, 100, 200, old, new)
        self.assertEqual(
            body, struct.pack(">QQ", 100, 200) + b"R\x02\x02\x00\x02\x08\x02\x04\x06"
        )
        for cap in range(1, 10):
            at, until, found = direct.candidates(["A", "B", "C"], {"A": cap}, 2, body)
            self.assertEqual((at, until), (100, 200))
            self.assertEqual(
                found,
                {"A": {"origin": 2, "through": 2, "total": 2}} if 2 <= cap < 8 else {},
            )
        self.assertEqual(direct.encode(2, 100, 200, old, old | {"A": 9}), b"")

    def test_parse_entire_frame_even_when_only_first_item_is_watched(self):
        head = struct.pack(">QQ", 100, 200)
        body = head + b"R\x02\x02\x00\x02\x08\x02\x04\x06"
        for bad in (
            *[body[:n] for n in range(len(body))],
            bytearray(body),
            body + b"\x00",
            body + b"\x01" * 100,
            head + b"B\x02",
            head + b"R\x02\x00",
            head + b"R\x82\x00" + body[18:],
            body[:-3] + b"\x00\x04\x06",
            body[:-3] + b"\x03\x04\x06",
            body[:-2] + b"\x00\x06",
            body[:-2] + b"\x06\x06",
            body[:-2] + b"\x07\x06",
            body[:-1] + b"\x86\x00",
            struct.pack(">QQ", 200, 200) + body[16:],
        ):
            with self.assertRaises(ValueError):
                direct.candidates(["A", "B", "C"], {"A": 2}, 2, bad)
        for keys, caps, seq in (
            (list("ABC"), {"A": 2}, 3),
            (list("CBA"), {"A": 2}, 2),
            (list("ABB"), {"A": 2}, 2),
            (list("ABC"), {"Z": 2}, 2),
            (list("ABC"), {}, 2),
            (list("ABC"), {"A": True}, 2),
        ):
            with self.assertRaises(ValueError):
                direct.candidates(keys, caps, seq, body)
        for at, until in (
            (0, 1),
            (1, 1),
            (2, 1),
            (True, 2),
            (1, 2.0),
            (1, direct.MAX_TIME),
        ):
            with self.assertRaises(ValueError):
                direct.encode(2, at, until, PRICES, NOW)
        with self.assertRaises(ValueError):
            direct.encode(2, 100, 200, PRICES, {"A": 1})

    def test_exact_predicate_and_snapshot_on_large_and_sparse_catalogs(self):
        rng = random.Random(493)
        for count in (1, 129, 2000):
            keys = [f"P{i:04}" for i in range(count)]
            old = {k: rng.randint(1, MAX) for k in keys}
            old[keys[0]] = MAX
            new = {k: rng.randint(1, MAX) for k in keys}
            new[keys[0]] = 1
            caps = {k: rng.randint(1, MAX) for k in keys[::2]}
            caps[keys[0]] = 1
            raw = direct.totals(MAX, list(new.values()))
            self.assertEqual(direct.unpack(MAX, keys, raw), new)
            for prices in (new, old | {keys[0]: 1}, dict.fromkeys(keys, 1)):
                body = direct.encode(MAX, 1, direct.MAX_TIME - 1, old, prices)
                expected = {
                    k: {"origin": MAX, "through": MAX, "total": prices[k]}
                    for k, v in caps.items()
                    if prices[k] <= v < old[k]
                }
                self.assertEqual(direct.candidates(keys, caps, MAX, body)[2], expected)


class PrivateWatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "watch.db"
        timer = patch.object(direct.p.f, "now", return_value=11000)
        self.now = timer.start()
        self.addCleanup(timer.stop)
        enrolled = direct.enroll(self.path, SHOP, CAPS, 1, 9000, PRICES)
        self.assertEqual(
            enrolled,
            {"status": "enrolled", "through": 1, "pending": {}, "may_display": False},
        )
        self.body = direct.encode(2, 10000, 13000, PRICES, NOW)
        self.request = {
            "series": SHOP,
            "through": 2,
            "deadline": 13000,
            "carts": {k: quote(k, v) for k, v in NOW.items()},
        }
        self.emit = Mock(return_value=True)
        self.allowed = Mock(return_value=True)

    def state(self):
        with direct.p.locked(self.path, "agent") as state:
            return state

    def send(self, **updates):
        return direct.deliver(
            self.path, self.request | updates, self.emit, allowed=self.allowed
        )

    def consume(self):
        reply = direct.receive(self.path, SHOP, 2, self.body)
        self.assertFalse(reply["may_display"])
        self.assertEqual(
            reply["pending"],
            {k: {"origin": 2, "through": 2, "total": NOW[k]} for k in CAPS},
        )
        self.assertEqual(self.state()["prices"], {"A": 99000, "B": 100000})
        self.emit.assert_not_called()

    def test_loss_does_not_reconstruct_missed_crossings(self):
        # Drop revision 2. A stays within budget and B returns above it.
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.state()["prices"], {})
        third = {"A": 98000, "B": 110000, "C": 93000}
        body = direct.encode(3, 10200, 13000, NOW, third)
        reply = direct.receive(self.path, SHOP, 3, body)
        self.assertEqual(reply["pending"], {})
        self.assertEqual(self.send(through=3)["status"], "empty")
        with self.assertRaises(ValueError):
            direct.receive(self.path, SHOP, 2, self.body)
        # Any number of absent ticks may intervene. The new endpoints
        # establish B's entry independently of the enrollment prices.
        body = direct.encode(42, 10400, 13000, third, third | {"B": 100000})
        reply = direct.receive(self.path, SHOP, 42, body)
        self.assertEqual(
            reply["pending"], {"B": {"origin": 42, "through": 42, "total": 100000}}
        )
        self.assertEqual(self.send(through=42)["cards"], [["B", 100000, 42]])

    def test_replay_wrong_revision_clock_and_deadline_leave_state_intact(self):
        self.consume()
        before = self.state()
        for name, seq, body in (
            (SHOP, 2, self.body),
            (SHOP, 3, self.body),
            (SHOP, 3, b""),
            ("Other", 3, direct.encode(3, 10500, 13000, PRICES, NOW)),
            (SHOP, 3, direct.encode(3, 10000, 13000, PRICES, NOW)),
            (SHOP, 3, direct.encode(3, 11001, 13000, PRICES, NOW)),
            (SHOP, 3, direct.encode(3, 10200, 11000, PRICES, NOW)),
        ):
            with self.assertRaises(ValueError):
                direct.receive(self.path, name, seq, body)
            self.assertEqual(self.state(), before)
        for changes in (
            {"through": 3},
            {"deadline": 12999},
            {"deadline": 13001},
            {"deadline": 13000.0},
            {"series": "Other"},
            {"carts": []},
            {"extra": 1},
        ):
            with self.assertRaises(ValueError):
                self.send(**changes)
            self.assertEqual(self.state(), before)
        self.emit.assert_not_called()
        self.assertEqual(self.send()["status"], "accepted")
        self.emit.assert_called_once_with((("A", 99000), ("B", 100000)), 12100)
        with self.assertRaises(ValueError):
            direct.receive(self.path, SHOP, 2, self.body)
        self.assertEqual(self.send()["status"], "empty")
        self.emit.assert_called_once()

    def test_new_frame_supersedes_all_old_candidates_even_without_a_match(self):
        self.consume()
        newer = direct.encode(3, 10200, 14000, NOW, NOW | {"C": 88000})
        direct.receive(self.path, SHOP, 3, newer)
        self.assertEqual(self.state()["pending"], {})
        self.assertEqual(self.state()["prices"], {})
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.send(through=3, deadline=14000)["status"], "empty")
        self.emit.assert_not_called()

    def test_cart_gates_and_partial_consumption(self):
        self.consume()
        self.allowed.return_value = False
        self.assertEqual(self.send()["status"], "denied")
        self.allowed.return_value = True
        self.assertEqual(self.send(carts={})["status"], "held")
        bad = quote("A", 99000)
        bad["fee"] += 1
        with self.assertRaises(ValueError):
            self.send(carts={"A": bad})
        empty = quote("A", 99000) | {
            "stock": False,
            "quantity": 0,
            "total": None,
            "fee": None,
        }
        self.assertEqual(
            self.send(carts={"A": empty, "B": quote("B", 101000)})["status"], "held"
        )
        self.assertEqual(
            self.send(carts={"A": quote("A", 99000) | {"until": 11700}})["status"],
            "stale",
        )
        self.now.return_value = 12100
        self.assertEqual(self.send()["status"], "stale")
        self.now.return_value = 12300
        self.assertEqual(self.send()["status"], "expired")
        self.emit.assert_not_called()
        self.now.return_value = 11000
        self.assertEqual(
            self.send(carts={"A": quote("A", 99000)})["cards"], [["A", 99000, 2]]
        )
        self.assertEqual(set(self.state()["pending"]), {"B"})
        self.assertEqual(self.send()["cards"], [["B", 100000, 2]])
        self.assertEqual(self.send()["status"], "empty")
        self.assertEqual(self.emit.call_count, 2)

    def test_parallel_duplicates_and_uncertain_claim_are_not_retried(self):
        self.consume()
        self.emit.return_value = False
        with ThreadPoolExecutor(4) as workers:
            jobs = [workers.submit(self.send) for _ in range(6)]
        outcomes = [job.result()["status"] for job in jobs]
        self.assertCountEqual(outcomes, ["uncertain"] + ["empty"] * 5)
        self.emit.assert_called_once()
        self.assertEqual(self.send()["status"], "empty")

    def test_withdrawal_erases_watch_and_prevents_resurrection(self):
        self.consume()
        for _ in range(2):
            self.assertEqual(direct.p.withdraw(self.path)["status"], "withdrawn")
        self.assertEqual(
            self.send(), {"through": 2, "cards": [], "status": "withdrawn"}
        )
        newer = direct.encode(3, 10200, 13000, PRICES, NOW)
        self.assertEqual(
            direct.receive(self.path, SHOP, 3, newer)["status"], "withdrawn"
        )
        self.assertEqual(self.state(), {"head": [2], "closed": True})
        self.allowed.assert_not_called()
        self.emit.assert_not_called()
