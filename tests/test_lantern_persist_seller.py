import sqlite3
import unittest
from itertools import permutations

from optional import lantern_persist_seller as s


class Seller(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = s.verify()

    def test_reopen_after_process_death(self):
        cases = s.crashes(disk=True)
        self.assertEqual(cases, self.doc["checkpoints"])
        self.assertEqual([cases[k]["extra"] for k in s.CUTS], [1, 1, 0])
        self.assertEqual([cases[k]["accepted"] for k in s.CUTS], [1, 2, 1])
        self.assertTrue(all(r["distinct"] == 1 for r in cases.values()))

    def test_rollback_is_atomic(self):
        with s.store(journal=True) as store:
            store.change(1, 302700)
            store.drain()
            store.db.execute(
                "CREATE TRIGGER fail BEFORE INSERT ON jobs BEGIN SELECT RAISE(ABORT, 'fail'); END"
            )
            with self.assertRaises(sqlite3.IntegrityError):
                store.change(1, 0)
            self.assertEqual(
                store.db.execute("SELECT * FROM offers").fetchall(), [(1, 1, 302700, 1)]
            )
            self.assertEqual(store.pending(), [])

    def test_newer_revision_survives_earlier_confirmation(self):
        for journal in (True, False):
            with self.subTest(journal=journal), s.store(journal=journal) as shop:
                shop.change(1, 297700)
                (old,) = shop.pending()
                shop.change(1, 0)
                shop.change(2, 300001)
                shop.accept(old)
                shop.confirm(old)
                shop.confirm(old)
                self.assertEqual(shop.pending(), [(1, 2), (2, 1)])
                for packet in ((1, 3), (2, 2), (3, 1), (True, 1), (1, False), (1, 0)):
                    with self.assertRaises(ValueError):
                        shop.confirm(packet)
                self.assertEqual(shop.drain(), [(1, 2), (2, 1)])
                self.assertEqual(shop.receipts(), [(1, 1), (1, 2), (2, 1)])
                self.assertEqual(shop.pending(), [])
                with self.assertRaises(ValueError):
                    shop.change(3, -1)

    def test_all_valid_orders(self):
        expected = {
            "".join(p): 1 if p.index("a") > p.index("b") else 2
            for p in permutations("aAwbB")
            if p.index("a") < p.index("A")
            and p.index("w") < p.index("b") < p.index("B")
        }
        rows = self.doc["races"]
        self.assertEqual(len(rows), 10)
        self.assertEqual({r["order"]: r["last"] for r in rows}, expected)
        self.assertEqual(sum(v == 1 for v in expected.values()), 3)
        self.assertTrue(all(r["max"] == 2 for r in rows))
        self.assertEqual(
            self.doc["serialized"], {"one_job": 1, "reconciled": 2, "extra": 1}
        )

    def test_backlog_size(self):
        for k in range(9):
            rows = self.doc["bursts"][str(2**k)]
            for path, n in (("journal", 64 * 2**k), ("latest", 64)):
                self.assertEqual(
                    rows[path],
                    {"attempts": n, "pending": n, "latest": 64, "withdrawn": 4},
                )

    def test_matched_cadence_and_first_probe(self):
        self.assertEqual(s.observe([(0, 0)], 1, 1, 1), (1, 0, 0))
        self.assertEqual(s.observe([(1, 1)], 1, 1, 1), (0, 1, 0))
        self.assertEqual(s.observe([(1, 1)], 1, 2, 1), (1, 0, 1))
        for n in s.WIDTHS:
            a = self.doc["windows"][str(n)]
            b = self.doc["windows"]["journal" + str(n)]
            self.assertEqual(a["sends"], min(64, 64 // n + 1))
            self.assertEqual(b["sends"], 64)
            for lag in (0, 1):
                for path in (a, b):
                    expected = [48 // n * min(n, width - lag) for width in s.WIDTHS]
                    self.assertEqual(path["lag"][str(lag)]["triggered"], expected)
            self.assertEqual(a["lag"]["0"]["stale_first_hint"], [0] * 5)
            self.assertEqual(
                b["lag"]["0"]["stale_first_hint"],
                [48 - 48 // n * min(n, w) for w in s.WIDTHS],
            )

    def test_public_trigger_needs_alignment(self):
        for interval in (16, 32, 64):
            times = set(range(0, 65, interval))
            report = self.doc["expedited"][str(interval)]
            self.assertEqual(report["matched"]["triggered"], 192)
            self.assertEqual(report["matched"]["stale_first_hint"], 48)
            total = hits = 0
            for start in range(48):
                for width in s.WIDTHS:
                    end = start + width
                    hits += any(start <= t and t + 1 < end for t in times)
                    # The last edit is at second 63. No new work at the final flush.
                    total += len(times | {start, end}) - int(end == 63)
            self.assertEqual(total, report["matched"]["attempts"])
            self.assertEqual(hits, report["private"]["triggered"])
        self.assertEqual((total, hits), (954, 4))
        # Even the two public edges alone suffice if every personal window coincides.
        aligned = [
            s.observe([(t, t) for t in (start, start + width)], start, width, 1)
            for start in range(48)
            for width in s.WIDTHS
        ]
        self.assertEqual(sum(row[2] for row in aligned), 192)
        self.assertEqual(s.observe([], 1, 16, 1), (0, 0, 0))

    def test_evidence_tampering(self):
        raw = s.OUT.read_bytes()
        with self.assertRaises(ValueError):
            s.verify(raw.replace(b'"attempts": 954', b'"attempts": 955'))
