"""No stale revival after a restart or a same-version conflict."""

import itertools
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from tools.lantern_chime import Notice, parse
from tools.lantern_chime_inbox import Inbox
from tools.lantern_chime_seller import SAMPLE, SAMPLE_TIME, export, utc

UID = "ow-LEAD-B@shop.invalid"
T = utc(SAMPLE_TIME)
ORIGIN = "one"


def body(n, dt=20000, cancel=False, fmt="ical"):
    return Notice(UID, n, T, T + dt, cancel).render(fmt, approved=True)


class InboxTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.db"
        with closing(sqlite3.connect(self.path)) as conn:
            Inbox.enroll(conn, ORIGIN, UID, T, T + 60000, allowed=True)

    def offer(self, payload=None, now=T, allowed=True, source=ORIGIN, fmt="ical"):
        with closing(sqlite3.connect(self.path)) as db:
            result = Inbox(db, ORIGIN, UID).observe(
                now, source=source, allowed=allowed, raw=payload, fmt=fmt
            )
            self.assertFalse(result["execute"] or result["notify"])
            return result

    def test_tie(self):
        self.assertEqual(self.offer(body(1))["candidate_ms"], T + 20500)
        self.assertEqual(self.offer(body(1, 30000))["state"], "conflict")
        self.assertIsNone(self.offer(body(1))["candidate_ms"])
        self.assertEqual(self.offer(body(2))["state"], "scheduled")
        self.assertEqual(self.offer(body(3, cancel=True))["state"], "cancelled")
        self.assertIsNone(self.offer(body(2))["candidate_ms"])
        self.assertEqual(self.offer(body(4), now=T + 30000)["candidate_ms"], T + 30000)
        self.assertEqual(self.offer(now=T + 60000)["state"], "expired")

    def test_revoke(self):
        self.offer(body(3))
        self.assertEqual(self.offer(allowed=False)["state"], "revoked")
        self.assertIsNone(self.offer(body(4))["candidate_ms"])

    def test_two_formats(self):
        raw = export(SAMPLE.read_bytes(), now=T)
        self.assertEqual(
            parse(raw, UID),
            parse(export(SAMPLE.read_bytes(), now=T, fmt="html"), UID, "html"),
        )
        self.assertEqual(
            self.offer(body(1, fmt="html"), fmt="html"), self.offer(body(1))
        )

    def test_reject(self):
        self.offer(body(1))
        for raw in (
            b"",
            body(2) + b" ",
            body(2).replace(b"LEAD-B", b"LEAD-C"),
            body(2).replace(b"SEQUENCE:2", b"SEQUENCE:02"),
            body(2).replace(b"\r\n", b"\n"),
            body(2).replace(b"END:VEVENT", b"BEGIN:VALARM\r\nEND:VALARM\r\nEND:VEVENT"),
            body(2, -1000),
        ):
            with self.assertRaises(ValueError):
                self.offer(raw)
        with self.assertRaises(ValueError):
            self.offer(body(3), source="another")
        with self.assertRaises(ValueError):
            self.offer(now=T - 1)
        self.assertEqual(self.offer()["seq"], 1)

    def test_older_does_not_revive(self):
        for i, order in enumerate(itertools.permutations((1, 2, 3, 4))):
            for n in order:
                self.offer(body(4 * i + n, cancel=n == 4))
            self.assertEqual(self.offer()["state"], "cancelled")
