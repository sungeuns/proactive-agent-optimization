"""Rank only approved page numbers and preserve unconfirmed work."""

import unittest
from pathlib import Path

from tools import sitemap_queue as sq

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/directory"
LINKS = (EXAMPLES / "approved.txt").read_text().splitlines()
BEFORE = (EXAMPLES / "old.xml").read_bytes()
AFTER = (EXAMPLES / "new.xml").read_bytes()


def snap(raw):
    return sq.snapshot(raw, sq.scope(LINKS))


class SitemapTest(unittest.TestCase):
    def test_order_and_precision(self):
        self.assertEqual(
            sq.audit(LINKS, BEFORE, AFTER, 3)["planned"],
            [{"line": 4, "reason": "changed"}, {"line": 1, "reason": "rotation"}],
        )
        reordered = AFTER.decode().splitlines()
        reordered[1:6] = reversed(reordered[1:6])
        self.assertEqual(snap("\n".join(reordered).encode()), snap(AFTER))
        self.assertEqual(
            sq.stamp("2031-01-01T08:30:00+09:00"), sq.stamp("2030-12-31T23:30:00Z")
        )
        self.assertEqual(sq.stamp("2031-01-01"), "2031-01-01")
        for s in ("2031-02-29", "2030-12-31T23:30:00", "2031-01-01T01:00:00+01:99"):
            with self.assertRaises(ValueError):
                sq.stamp(s)
        with self.assertRaises(ValueError):
            sq.audit(LINKS, BEFORE, AFTER, 1)

    def test_pending_retry_and_rotation(self):
        original = snap(BEFORE)
        queue = sq.Queue(LINKS, original)
        after = snap(AFTER)
        after[LINKS[2]] = after[LINKS[3]]
        for _ in range(2):
            self.assertEqual(queue.plan(after, 1), {3: "changed"})
        queue.confirm([3], [3])
        self.assertEqual(queue.plan(after, 1), {4: "changed"})
        queue.confirm([4])
        self.assertEqual(queue.plan(after, 1), {3: "recheck"})
        queue.confirm([3])
        self.assertEqual(queue.plan(after, 1), {1: "rotation"})
        self.assertEqual(queue.plan(original, 1), {3: "changed"})

    def test_missing_is_not_discount(self):
        original = snap(BEFORE)
        after = snap(AFTER)
        del original[LINKS[0]]
        del after[LINKS[2]]
        after[LINKS[1]] = None
        after[LINKS[4]] = original[LINKS[4]] = "2031-01-01"
        self.assertEqual(
            sq.changes(LINKS, original, after),
            {
                "added": [1],
                "undated": [2],
                "missing": [3],
                "changed": [4],
                "same_day": [5],
                "same": [],
            },
        )

    def test_invalid_scope_and_markup(self):
        for raw in (
            BEFORE.replace(b"urlset", b"sitemapindex"),
            BEFORE.replace(b"example", b"other"),
            BEFORE.replace(b"/1<", b"/3<"),
            BEFORE.replace(b"</loc>", b"</loc><loc/>"),
            BEFORE.replace(b"https://", b"https://name@"),
            b"<!DOCTYPE a>" + BEFORE,
            b"\x00" + BEFORE,
            BEFORE[:-12],
            b"a" * (sq.LIMIT + 1),
        ):
            with self.assertRaises(ValueError):
                snap(raw)
        for links in (
            [],
            LINKS * 2,
            LINKS + ["https://else.example/"],
            ["file:///tmp/X"],
        ):
            with self.assertRaises(ValueError):
                sq.scope(links)
