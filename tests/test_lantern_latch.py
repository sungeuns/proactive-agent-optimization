"""Exercise the seller and persistent agent with synthetic clocks and existing cart data."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from optional import lantern_sprint_trial as lab
from optional.lantern_route_run import SAMPLES, roster
from tools import lantern_latch as agent
from tools import lantern_latch_publish as seller

NOW = 1040


class Latch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = lab.load("repeat")["record"]["rows"]

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "device.db"

    def case(self, seq, extra):
        # Compress time only for these tests. Timestamps are not measurements.
        rows = self.rows[seq - 2 : seq + extra]
        packets = [deepcopy(row["full"][1][0]) for row in rows]
        for packet in packets:
            t = 100 + packet["seq"] * 10
            packet.update(at=t, expires=t + 1400)
            for r in packet["receipts"]:
                r.update(at=t + 1, end=t + 2)
        message, _, selected = seller.prepare(packets, NOW)
        # Model a new check by assigning the matching same-zone cart fixture
        # to the selected public sample. No real customer postcode is used.
        known = {p[1]["zone"]: p[1] for p in rows[-1]["truth"]}
        checks = [
            deepcopy(known[zone]) | {"sample": code, "at": 1000 + i, "end": 1001 + i}
            for i, (zone, code) in enumerate(selected.items())
        ]
        proof = seller.authorize(packets, checks, NOW)
        ticket = {
            "take_once": True,
            "head": seller.seller.head(packets[-1]),
            "proof": proof,
        }
        return packets, checks, message, ticket

    def call(self, op, payload, when=NOW):
        with patch.object(agent.f, "now", return_value=when):
            return agent.handle(self.path, "demo", op, payload)

    def register(self, packets, message, users=None):
        users = users or roster()
        body = seller.seller.head(packets[0]) | {"watches": users}
        self.assertEqual(self.call("init", body, 1)["active"], len(users))
        self.assertEqual(self.call("accept", message, 500)["status"], "stored")

    def test_full_protocol_vs_independent_cart_paths(self):
        for seq, extra in (
            (8, 1),
            (11, 1),
            (11, 2),
            (13, 1),
            (15, 1),
            (20, 1),
            (23, 1),
            (2, 8),
        ):
            with self.subTest(seq=seq, extra=extra):
                self.path = self.folder / f"{seq}-{extra}.db"
                packets, _, message, ticket = self.case(seq, extra)
                self.register(packets, message)
                totals = []
                for row in self.rows[seq - 2 : seq + extra]:
                    totals.append(
                        {
                            k: int(p[1]["cart"]["totals"]["total_price"])
                            for k, p in zip(SAMPLES, row["truth"], strict=True)
                        }
                    )
                expected = {}
                for w in roster():
                    path = [t[w["code"]] for t in totals]
                    if max(path[1:]) <= w["cap"] < path[0]:
                        expected[w["slot"]] = path[-1]
                result = self.call("pending", ticket)
                self.assertEqual((result["origin"], result["seq"]), (seq, seq + extra))
                actual = result["ready"]
                self.assertEqual({r["slot"]: r["sample_krw"] for r in actual}, expected)
                self.assertEqual(len(actual), len(expected))
                for row in actual:
                    self.assertEqual(row["start_before_ms"], 1000 + agent.WINDOW)
                    self.assertEqual(row["use_before_ms"], message["expires"])
                self.assertEqual(self.call("pending", ticket)["ready"], [])

    def test_new_entry_supersedes_only_the_slot_that_crossed_again(self):
        packets, _, message, ticket = self.case(11, 2)
        self.register(
            packets,
            message,
            [
                {"slot": "a", "code": "04524", "cap": 100000},
                {"slot": "b", "code": "04524", "cap": 100001},
            ],
        )
        _, _, later, second = self.case(13, 0)
        self.assertEqual(self.call("accept", later)["status"], "stored")
        # Both are now at 99,000. Only b stayed inside budget at 100,001.
        for body, slot in ((ticket, "b"), (second, "a")):
            (row,) = self.call("pending", body)["ready"]
            self.assertEqual((row["slot"], row["sample_krw"]), (slot, 99000))
        self.assertEqual(self.call("accept", later)["status"], "duplicate")
        self.assertEqual(self.call("pending", second)["ready"], [])

    def test_publisher_requires_complete_journal_and_checked_carts(self):
        packets, checks, _, _ = self.case(13, 2)
        for bad in (
            packets[:1],
            packets[::2],
            packets[:2] + packets[3:],
            packets[::-1],
            packets[:2] + packets[1:],
        ):
            with self.assertRaises(ValueError):
                seller.authorize(bad, checks, NOW)
        for key, value in (
            ("zone", 99),
            ("sample", "99999"),
            ("at", 1),
            ("end", NOW + 1),
            ("series", "OtherShop"),
        ):
            with self.assertRaises(ValueError):
                seller.authorize(packets, [checks[0] | {key: value}, *checks[1:]], NOW)
        broken = deepcopy(checks)
        broken[-1]["cart"]["totals"]["total_price"] = "1"
        for bad in (broken, checks[1:], checks[::-1], checks + checks):
            with self.assertRaises(ValueError):
                seller.authorize(packets, bad, NOW)
        packets[2]["expires"] = NOW
        with self.assertRaises(ValueError):
            seller.authorize(packets, checks, NOW)

    def test_disjoint_exact_coverage_even_outside_watched_zone(self):
        packets, _, message, ticket = self.case(20, 0)
        self.register(packets, message, [{"slot": "s", "code": "04524", "cap": 100000}])
        prices = ticket["proof"]["prices"]
        a, b, high, price = prices[-1]
        self.assertEqual(b, "99999")
        for altered in (
            prices[:-1],
            prices + prices[:1],
            prices[::-1],
            [*prices[:-1], [a, "99998", high, price]],
            [*prices[:-1], [a, b, high + 1, price]],
            [*prices[:-1], [a, b, high, price - 1]],
            [["00000", "99999", high, price]],
        ):
            with self.assertRaises(ValueError):
                self.call(
                    "pending", ticket | {"proof": ticket["proof"] | {"prices": altered}}
                )
        self.assertEqual(len(self.call("pending", ticket)["ready"]), 1)

    def test_bad_origin_identity_freshness_and_one_step_peak(self):
        packets, _, message, ticket = self.case(8, 1)
        self.register(packets, message)
        p = ticket["proof"]
        prices = deepcopy(p["prices"])
        prices[0][2] += 1
        for change in (
            {"checked": NOW + 1},
            {"checked": NOW - agent.WINDOW},
            {"expires": NOW},
            {"expires": message["expires"] + 1},
            {"origin": True},
            {"origin": 9},
            {"seq": 8},
            {"item": 11},
            {"sku": "LOC02"},
            {"series": "Other"},
            {"profile": "old"},
            {"prices": prices},
            {"extra": 1},
        ):
            with self.assertRaises(ValueError):
                self.call("pending", ticket | {"proof": p | change})
        for change in (
            {"take_once": 1},
            {"head": ticket["head"] | {"seq": 10}},
            {"extra": 1},
        ):
            with self.assertRaises(ValueError):
                self.call("pending", ticket | change)
        self.assertEqual(
            len(self.call("pending", ticket, 1000 + agent.WINDOW - 1)["ready"]), 36
        )

    def test_post_commit_deadline_and_no_replay(self):
        packets, _, message, ticket = self.case(2, 0)
        self.register(packets, message)
        ticket["proof"]["expires"] = NOW + 1
        with patch.object(agent.f, "now", side_effect=[NOW, NOW + 1]):
            reply = agent.handle(self.path, "demo", "pending", ticket)
        self.assertEqual(reply["ready"], [])
        ticket["proof"]["expires"] = message["expires"]
        self.assertEqual(self.call("pending", ticket, NOW + 2)["ready"], [])

    def test_expired_pending_then_one_ms_clock_reversal(self):
        packets, _, message, ticket = self.case(2, 0)
        self.register(packets, message)
        expiry = message["expires"]
        ticket["proof"]["checked"] = expiry - 30
        # A perfectly fresh proof against an expired notice must fail. Previously
        # the failed take undid both the deletion and the observed timestamp.
        with self.assertRaises(ValueError):
            self.call("pending", ticket, expiry)
        with self.assertRaises(ValueError):
            self.call("pending", ticket, expiry - 1)
        self.assertEqual(
            self.call("withdraw", {"slot": "s03b04"}, expiry - 1), {"withdrawn": 1}
        )
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(
                db.execute("SELECT checked FROM source").fetchone(), (expiry,)
            )
            self.assertEqual(db.execute("SELECT * FROM offers").fetchall(), [])
            self.assertEqual(db.execute("SELECT * FROM waiting").fetchall(), [])
        self.assertEqual(self.call("accept", message, expiry)["status"], "duplicate")
        with self.assertRaises(ValueError):
            self.call("pending", ticket, expiry + 1)

    def test_savepoint_does_not_commit_a_partly_consumed_command(self):
        packets, _, message, ticket = self.case(8, 1)
        self.register(packets, message)
        real = agent.take

        def rejected(*args):
            self.assertEqual(len(real(*args)["ready"]), 36)
            raise ValueError("Invalid after read")

        with patch.object(agent, "take", rejected), self.assertRaises(ValueError):
            self.call("pending", ticket)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(
                db.execute("SELECT head,checked FROM source").fetchone(), (8, NOW)
            )
        with self.assertRaises(ValueError):
            self.call("pending", ticket, NOW - 1)
        self.assertEqual(len(self.call("pending", ticket)["ready"]), 36)

    def test_withdraw_parallel_and_restart(self):
        packets, _, message, ticket = self.case(2, 0)
        self.register(packets, message)
        self.assertEqual(self.call("withdraw", {"slot": "s03b04"}), {"withdrawn": 1})
        self.assertEqual(self.call("accept", message)["status"], "duplicate")
        with self.assertRaises(ValueError):
            self.call("accept", message | {"expires": message["expires"] - 1})
        sync = Barrier(4)

        def consume(_):
            sync.wait(timeout=5)
            return agent.handle(self.path, "demo", "pending", ticket)["ready"]

        with (
            patch.object(agent.f, "now", return_value=NOW),
            ThreadPoolExecutor(4) as pool,
        ):
            batches = list(pool.map(consume, range(4)))
        self.assertEqual(sorted(map(len, batches)), [0, 0, 0, 1])
        (row,) = [item for batch in batches for item in batch]
        self.assertEqual(row["slot"], "s03b11")
        self.assertEqual(self.call("pending", ticket)["ready"], [])
        self.assertEqual(self.call("withdraw", {"slot": "s03b04"}), {"withdrawn": 0})

    def test_stream_restart_and_rejection_without_leaking_input(self):
        cmd = [sys.executable, "-I", "-B", agent.__file__, self.path, "demo"]
        first = seller.seller.head(self.rows[0]["full"][1][0])
        init = first | {"watches": [{"slot": "one", "code": "63122", "cap": 100000}]}
        for req, reply in (
            (["init", init], {"seq": 1, "active": 1}),
            (["withdraw", {"slot": "one"}], {"withdrawn": 1}),
        ):
            p = subprocess.run(
                cmd,
                input=agent.f.encode(req) + b"\n",
                capture_output=True,
                timeout=8,
                check=True,
            )
            self.assertEqual(json.loads(p.stdout), reply)
        for bad in (
            b"{}",
            b'["withdraw",{"slot":"one","slot":"two"}]\n',
            b"1\n",
            b"x" * 140000,
        ):
            p = subprocess.run(
                cmd, input=bad, capture_output=True, timeout=8, check=False
            )
            self.assertEqual((p.returncode, p.stdout), (2, b""))
            self.assertNotIn(b"Traceback", p.stderr)
            self.assertNotIn(b"63122", p.stderr)
