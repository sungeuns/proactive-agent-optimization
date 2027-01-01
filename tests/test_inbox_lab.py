"""Regrade local SMTP/IMAP observations without a server, JVM or live credentials."""

import hashlib
import json
import unittest
from collections import Counter
from unittest.mock import Mock, patch

from optional import inbox_lab as fixture
from optional import inbox_lab_follow as follow
from optional import inbox_lab_trial as trial


def snapshot(path, digest):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise AssertionError("Changed trial")
    data = json.loads(raw)
    if raw != trial.canonical(data):
        raise AssertionError("Unexpected encoding")
    return data


class Inboxes(unittest.TestCase):
    def setUp(self):
        self.messages = snapshot(
            trial.REPORT,
            "3efba4d9f6fc536168c7401d1ae0d04d43762042550cfd2561a113977f373c0f",
        )
        self.reconnects = snapshot(
            follow.REPORT,
            "dd4fb774734e20c056ac980730f3e5fd3ef09236d663164a8d86196f888f916b",
        )

    def test_first_batch_and_select(self):
        rows = trial.verify(self.messages)
        totals = Counter()
        for row in rows.values():
            totals.update(row)
        self.assertEqual((totals["rounds"], totals["sent"]), (36, 60))
        self.assertEqual([totals[k + "_read"] for k in trial.ARMS], [24, 54, 60])
        self.assertEqual([totals[k + "_searches"] for k in trial.ARMS], [24, 24, 60])
        self.assertEqual([totals[k + "_fetches"] for k in trial.ARMS], [24, 24, 36])
        self.assertEqual(rows["burst"]["latest_read"], 6)
        self.assertEqual(rows["burst"]["backlog_read"], 24)
        self.assertEqual(rows["away"]["backlog_wakes"], 0)
        self.assertEqual(rows["away"]["resume_read"], 6)
        self.assertEqual(rows["quiet"]["resume_read"], 0)

    def test_mixed_message_labels_are_not_accepted(self):
        self.messages["trials"][0]["arms"]["resume"]["reads"][-1][2][0][1] = 2
        with self.assertRaises(ValueError):
            trial.verify(self.messages)

    def test_checkpoint_cannot_advance_on_empty_rounds(self):
        self.messages["trials"][2]["before"] += 1
        with self.assertRaises(ValueError):
            trial.verify(self.messages)

    def test_reconnects(self):
        costs = follow.verify(self.reconnects)
        for scenario, reads, commands in (
            ("sparse", 6, [33, 6, 3]),
            ("busy", 33, [60, 60, 30]),
        ):
            data = costs[scenario]
            self.assertEqual([data[k]["read"] for k in follow.MODES], [reads] * 3)
            self.assertEqual(
                [data[k]["search"] + data[k]["fetch"] for k in follow.MODES], commands
            )
        self.reconnects["sparse"][9]["range"]["pairs"].clear()
        with self.assertRaises(ValueError):
            follow.verify(self.reconnects)

    def test_reset_or_missing_stamp(self):
        self.assertEqual(follow.query("range", 10, 10, 9, None), "search")
        self.assertEqual(follow.query("range", 10, 10, 9, 10), "skip")
        self.assertEqual(follow.query("range", 10, 10, 9, 11), "range")
        for mode, previous, epoch, uid, upper in [
            ("skip", 9, 10, 9, 11),
            ("range", 10, 10, 9, 8),
            ("range", 0, 0, 9, 11),
            ("range", 10, 10, 9, 4294967296),
            ("unknown", 1, 1, 0, 1),
        ]:
            with self.assertRaises(ValueError):
                follow.query(mode, previous, epoch, uid, upper)

    def test_inbox_identity_and_port(self):
        for a, b in [(25, 40001), (45000, 45000), (45000, 65536)]:
            with self.assertRaises(ValueError):
                fixture.Box(a, b, ("x", "y"))
        box = fixture.Box(42000, 43000, ("legacy", "local"))
        self.assertNotIn("legacy", str(box))
        with patch.object(fixture.imaplib, "IMAP4") as mock:
            for i in (-1, False, 2):
                with self.assertRaises(ValueError):
                    box.connect(i)
            mock.assert_not_called()
            mock.return_value.capabilities = ()
            with self.assertRaises(RuntimeError):
                box.connect(0)
            mock.assert_called_once_with("127.0.0.1", 43000, timeout=10)
            mock.return_value.shutdown.assert_called_once()

    def test_search_excludes_replayed_identifier(self):
        m = Mock()
        m.uid.return_value = ("OK", [b"40 41"])
        self.assertEqual(trial.search(m, 40), [41])
        m.uid.return_value = ("OK", [b"41 41"])
        with self.assertRaises(ValueError):
            trial.search(m, 40)

    def test_body_read_uses_peek_and_rejects_unrelated_address(self):
        m = Mock()
        msg = (
            b"To: buyer0@example.invalid\r\nFrom: store@example.invalid\r\n"
            b"Subject: OfferWatch fixture\r\nX-Trial-Label: 11\r\n\r\nsynthetic notice 11"
        )
        m.uid.return_value = ("OK", [(b"4 (FLAGS () UID 15 BODY[]", msg), b")"])
        self.assertEqual(trial.proof(m, [15], 0), [[15, 11]])
        m.uid.assert_called_once_with("FETCH", "15", "(UID FLAGS BODY.PEEK[])")
        with self.assertRaises(ValueError):
            trial.proof(m, [15], 1)
