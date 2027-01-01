"""Exercise public notices, a receiver and a temporary SQLite outbox entirely offline."""

import json
import sqlite3
import unittest
from contextlib import closing
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.mqtt_outbox import flush, stage
from tools.mqtt_watch import Board, decode, encode, notice

END = 2_000_000_000
LIMIT = 2**53


class NoticeTests(unittest.TestCase):
    def test_wire_format_and_integer_boundaries(self):
        example = notice(1, 95000, END)
        self.assertEqual(
            encode(example),
            b'{"amount":95000,"end":2000000000,"rev":1,"sku":"LAMP","state":"live"}',
        )
        self.assertEqual(decode(encode(example).ljust(256)), example)
        high = notice(LIMIT - 1, LIMIT - 1, LIMIT - 1, "A_" + "Z" * 30)
        self.assertEqual(decode(encode(high)), high)
        self.assertEqual(decode(encode(notice(2, 0, END)))["state"], "withdrawn")

    def test_strict_schema_on_both_sides(self):
        example = notice(1, 95000, END)
        cases = (
            [
                {name: v}
                for name in ("amount", "rev", "end")
                for v in (-1, True, 1.0, "1", None, LIMIT)
            ]
            + [
                {"sku": s}
                for s in ("", "a", "1BAD", "A/B", "A+", "A#", "A\n", "A" * 33)
            ]
            + [
                {"rev": 0},
                {"end": 0},
                {"amount": 0},
                {"state": "withdrawn"},
                {"state": "reserved"},
                {"ceiling": 100000},
            ]
        )
        for changes in cases:
            with self.subTest(changes=changes):
                invalid = example | changes
                with self.assertRaises(ValueError):
                    encode(invalid)
                with self.assertRaises(ValueError):
                    decode(json.dumps(invalid).encode())
        with self.assertRaises(ValueError):
            decode(b'{"rev":1}')

    def test_reject_duplicate_json_keys_and_non_wire_bodies(self):
        body = encode(notice(1, 95000, END))
        # A duplicate that decodes to the same key and value must still fail.
        duplicate = body[:-1] + rb',"r\u0065v":1}'
        for invalid in (
            b"",
            b"[]",
            b"null",
            b"\xff",
            body.decode(),
            bytearray(body),
            body.ljust(257),
            duplicate,
            body + body,
        ):
            with self.subTest(bad=repr(invalid)), self.assertRaises(ValueError):
                decode(invalid)


class BoardTests(unittest.TestCase):
    def test_exact_price_and_exclusive_end(self):
        board = Board(["LAMP"])
        self.assertFalse(board.candidate("LAMP", 100000, 0))
        board.accept("LAMP", encode(notice(1, 95000, END)))
        self.assertTrue(board.candidate("LAMP", 95000, END - 1))
        self.assertFalse(board.candidate("LAMP", 94999, END - 1))
        self.assertFalse(board.candidate("LAMP", 95000, END))
        self.assertFalse(board.candidate("UNKNOWN", 95000, 0))
        self.assertFalse(board.candidate("LAMP", 0, 0))
        self.assertTrue(board.candidate("LAMP", LIMIT - 1, 0))
        self.assertFalse(board.candidate("LAMP", LIMIT - 1, LIMIT - 1))
        for bad in (-1, True, False, 1.0, float("inf"), float("nan"), "0", None, LIMIT):
            for budget, at in ((bad, 0), (100000, bad)):
                with self.subTest(budget=budget, at=at), self.assertRaises(ValueError):
                    board.candidate("LAMP", budget, at)

    def test_topic_binding_and_revision_conflict_leave_state_intact(self):
        board = Board(["LAMP", "OTHER"])
        live = notice(3, 95000, END)
        self.assertTrue(board.accept("LAMP", encode(live)))
        self.assertFalse(board.accept("LAMP", json.dumps(live).encode()))
        for sku, item in (
            ("LAMP", notice(3, 0, END)),
            ("LAMP", notice(3, 95000, END + 1)),
            ("OTHER", live),
            ("NEW", notice(4, 100, END, "NEW")),
        ):
            with self.subTest(sku=sku, item=item), self.assertRaises(ValueError):
                board.accept(sku, encode(item))
        self.assertEqual(board.items, {"LAMP": live})

    def test_any_delivery_order_stops_at_withdrawal_until_newer_version(self):
        states = [notice(1, 110000, END), notice(2, 95000, END), notice(3, 0, END)]
        for order in permutations(states):
            board = Board(["LAMP"])
            last = 0
            for item in order:
                self.assertEqual(board.accept("LAMP", encode(item)), item["rev"] > last)
                last = max(last, item["rev"])
                self.assertFalse(board.accept("LAMP", encode(item)))
                self.assertEqual(board.candidate("LAMP", 100000, 0), last == 2)
            self.assertTrue(board.accept("LAMP", encode(notice(4, 92000, END))))
            self.assertTrue(board.candidate("LAMP", 100000, 0))


class OutboxTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "outbox.sqlite"
        self.sent = []

    def ack(self, item):
        self.sent.append(item)
        return 0

    def test_initial_flush_and_no_pending_rows(self):
        for _ in range(2):
            self.assertIsNone(flush(self.path, "LAMP", self.fail))
        stage(self.path, notice(1, 99000, END))
        self.assertIsNone(flush(self.path, "OTHER", self.fail))
        self.assertEqual(flush(self.path, "LAMP", self.ack), 1)
        self.assertIsNone(flush(self.path, "LAMP", self.fail))

    def test_callback_exception_rolls_back_then_retries_from_disk(self):
        initial = notice(1, 99000, END)
        stage(self.path, initial)

        def interrupted(item):
            item["amount"] = 1
            raise TimeoutError("No acknowledgement")

        with self.assertRaises(TimeoutError):
            flush(self.path, "LAMP", interrupted)
        self.assertFalse(stage(self.path, initial.copy()))
        self.assertEqual(flush(self.path, "LAMP", self.ack), 1)
        self.assertEqual(self.sent, [initial])

    def test_only_success_or_no_matching_subscribers_marks_sent(self):
        stage(self.path, notice(3, 95000, END))
        for code in (None, False, True, 0.0, 16.0, "0", 1, 128, 135):
            with self.subTest(code=code), self.assertRaises(ValueError):
                flush(self.path, "LAMP", lambda item, rc=code: rc)
        self.assertEqual(flush(self.path, "LAMP", lambda _: 16), 3)
        self.assertIsNone(flush(self.path, "LAMP", self.fail))

    def test_latest_replaces_failed_revision_without_affecting_another_item(self):
        old = notice(2, 95000, END)
        stop = notice(3, 0, END)
        other = notice(1, 93000, END, "OTHER")
        self.assertTrue(stage(self.path, old))
        with self.assertRaises(ValueError):
            flush(self.path, "LAMP", lambda _: 128)
        self.assertTrue(stage(self.path, other))
        self.assertTrue(stage(self.path, stop))
        self.assertFalse(stage(self.path, old))
        with self.assertRaises(ValueError):
            stage(self.path, notice(3, 91000, END))
        self.assertEqual(flush(self.path, "LAMP", self.ack), 3)
        self.assertEqual(flush(self.path, "OTHER", self.ack), 1)
        self.assertEqual(self.sent, [stop, other])
        self.assertFalse(stage(self.path, stop))
        self.assertFalse(stage(self.path, old))
        self.assertIsNone(flush(self.path, "LAMP", self.fail))

    def test_crash_after_send_before_mark_is_deduplicated_by_receiver(self):
        board = Board(["LAMP"])
        accepted = []

        def deliver(item):
            accepted.append(board.accept("LAMP", encode(item)))
            return 0

        self.assertTrue(stage(self.path, notice(1, 95000, END)))
        self.assertEqual(flush(self.path, "LAMP", deliver, skip_mark=True), 1)
        self.assertEqual(flush(self.path, "LAMP", deliver), 1)
        self.assertIsNone(flush(self.path, "LAMP", self.fail))
        self.assertTrue(stage(self.path, notice(2, 0, END)))
        self.assertEqual(flush(self.path, "LAMP", deliver), 2)
        self.assertEqual(accepted, [True, False, True])
        self.assertFalse(board.candidate("LAMP", 100000, 0))

    def test_inconsistent_disk_row_never_reaches_sender(self):
        original = notice(7, 90000, END)
        stage(self.path, original)
        for body in (
            b"{}",
            encode(original | {"rev": 8}),
            encode(original | {"sku": "OTHER"}),
        ):
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("UPDATE latest SET message=? WHERE sku=?", (body, "LAMP"))
            with self.assertRaises(ValueError):
                flush(self.path, "LAMP", self.fail)

    def test_lost_ack_then_withdrawal_supersedes_retry_on_reopen(self):
        board = Board(["LAMP"])
        live = notice(13, 95000, END)
        withdrawn = notice(14, 0, END)
        delivered = []

        def deliver(item):
            delivered.append(item)
            board.accept("LAMP", encode(item))
            if item == live:
                raise TimeoutError("Delivered before reply was lost")
            return 0

        self.assertTrue(stage(self.path, live))
        with self.assertRaises(TimeoutError):
            flush(self.path, "LAMP", deliver)
        self.assertTrue(board.candidate("LAMP", 100000, END - 1))
        self.assertTrue(stage(self.path, withdrawn))
        with self.assertRaises(ValueError):
            stage(self.path, notice(15, 85000, END) | {"budget": 100000})
        self.assertEqual(flush(self.path, "LAMP", deliver), 14)
        self.assertFalse(board.candidate("LAMP", 100000, END - 1))
        self.assertIsNone(flush(self.path, "LAMP", self.fail))
        self.assertEqual(delivered, [live, withdrawn])
