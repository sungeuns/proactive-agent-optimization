"""Against a direct current-state oracle for all small event and outage schedules."""

import itertools
import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import lantern_sparse as measured
from tools import lantern_sparse as s
from tools import lantern_sparse_batch as batch

SAMPLES = Path(__file__).resolve().parents[1] / "examples/lantern"
OLD = (SAMPLES / "sparse-before.csv").read_text()
NEW = (SAMPLES / "sparse-after.csv").read_text()


class Reader(unittest.TestCase):
    def setUp(self):
        self.pub = s.Publisher("shop", "season")
        self.first = self.pub.issue(100)

    def test_order_and_tails(self):
        for width in range(1, 5):
            for size in range(7):
                for events in itertools.product(("tea", "lamp"), repeat=size):
                    board = s.Publisher("shop", "season", width)
                    cards = [board.issue(100)]
                    for k in events:
                        board.changed(k)
                        cards.append(board.issue(100 + len(cards)))
                    for i, before in enumerate(cards):
                        for fmt in ("html", "json"):
                            result = s.choose(
                                "range",
                                "tea",
                                before,
                                cards[-1].render(fmt),
                                fmt,
                                now=107,
                                permitted=True,
                            )
                            expected = size - i > width or "tea" in events[i:]
                            self.assertIs(result.check, expected)
                            self.assertEqual(result.next_card, cards[-1])

    def test_untrusted_and_incomplete_requests(self):
        self.pub.changed("tea")
        self.pub.changed("lamp")
        final = self.pub.issue(101)
        text = final.render("json")
        for body in (
            None,
            b"bad",
            text + " ",
            text.replace('"head":2', '"head":true'),
            text.replace('"store"', '"head":2,"store"'),
            text.replace("[1,", "[0,"),
            text.replace('"tea"', '"https://example.org"'),
            "[" * 4000 + "]" * 4000,
        ):
            decision = s.choose(
                "range", "tea", self.first, body, "json", now=101, permitted=True
            )
            self.assertTrue(decision.check)
            self.assertIsNone(decision.next_card)
        for fmt in ("html", "json"):
            for doc, t, why in (
                (s.Card("other", "season", 0, 101, ()), 101, "stale"),
                (s.Card("shop", "next", 0, 101, ()), 101, "reset"),
                (s.Card("shop", "season", 0, 101, ()), 101, "rollback"),
                (s.Card("shop", "season", 2, 101, ((2, "other"),)), 101, "conflict"),
                (final, 2102, "stale"),
                (self.pub.issue(102), 101, "stale"),
            ):
                dec = s.choose(
                    "scan", "tea", final, doc.render(fmt), fmt, now=t, permitted=True
                )
                self.assertEqual(dec.reason, why)
                self.assertTrue(dec.check)
            with self.assertRaises(ValueError):
                s.Card.read("<script>no()</script>" + final.render(fmt), fmt)
        for path in s.PATHS:
            self.assertEqual(
                s.choose(
                    path, "tea", self.first, text, "json", now=101, permitted=False
                ),
                s.Choice("revoked", False, None),
            )

    def test_commit_only_after_check(self):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "state.db"
            with closing(sqlite3.connect(p)) as db:
                s.save(db, "tea", None, self.first)
                self.pub.changed("tea")
                last = self.pub.issue(200)
                self.assertTrue(
                    s.choose(
                        "range",
                        "tea",
                        self.first,
                        last.render("json"),
                        "json",
                        now=201,
                        permitted=True,
                    ).check
                )
            with closing(sqlite3.connect(p)) as db:
                self.assertEqual(s.load(db, "tea"), self.first)
                s.save(db, "tea", self.first, last)
                for expected, new in [
                    (self.first, last),
                    (last, self.first),
                    (None, last),
                    (last, s.Card("other", "test", 0, 400, ())),
                ]:
                    with self.assertRaises(ValueError):
                        s.save(db, "tea", expected, new)
                self.assertEqual(s.load(db, "tea"), last)

    def test_repair_and_privacy(self):
        for events, missing in [
            ([], ["lamp", "tea"]),
            (["lamp"], ["tea"]),
            (["tea", "lamp"], []),
        ]:
            original, card, repairs = batch.reconcile(
                OLD, NEW, events, baseline=self.first, at=107, capacity=2
            )
            self.assertEqual(repairs, missing)
            self.assertEqual(card.head, 2)
            self.assertEqual(original.head, len(events))
            for fmt in ("html", "json"):
                self.assertNotIn("5000", card.render(fmt))
                self.assertEqual(s.Card.read(card.render(fmt), fmt), card)
        for bad in (
            NEW.replace("lamp", "glass"),
            NEW.replace("all", "0"),
            NEW.replace("lamp", "tea"),
            NEW.replace("soap", "Soap"),
            NEW.replace(",0,1", ",-1,1"),
            NEW.replace("5000", "5e3"),
            NEW.replace(",1,3000", ",01,3000"),
            NEW + "\n",
            NEW.replace("lamp", "<div>"),
        ):
            with self.assertRaises(ValueError):
                batch.reconcile(OLD, bad, [], baseline=self.first, at=107, capacity=2)
        with self.assertRaises(ValueError):
            batch.reconcile(
                OLD, NEW, ["unknown"], baseline=self.first, at=105, capacity=1
            )


class Trial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = measured.load()

    def test_summary(self):
        results = measured.check(self.doc)
        totals = measured.summary(results)
        for fmt in ("html", "json"):
            rows = [totals[fmt + "_" + k] for k in s.PATHS]
            self.assertEqual([r["shown"] for r in rows], [8, 7, 4, 6, 8])
            self.assertEqual([r["http"] for r in rows], [65, 54, 31, 40, 48])
            self.assertEqual([r["contacts"] for r in rows], [0, 41, 41, 41, 41])
        for group in results.values():
            for mode in s.PATHS:
                for k in ("shown", "http", "checks", "contacts", "reasons"):
                    self.assertEqual(group["html_" + mode][k], group["json_" + mode][k])
        self.assertEqual(
            [self.doc[k] for k in ("requests", "guests", "orders")], [529, 91, 0]
        )

    def test_mutations(self):
        for i, path, value in (
            (0, ["writes", 0, "probe", "wire"], 0),
            (1, ["arms", "html_last", "reason"], "direct"),
            (2, ["arms", "json_range", "notice"], None),
            (3, ["report", "state", "tea"], 2),
            (4, ["writes", 0, "log", "events", 0, "changed"], False),
            (5, ["stamp"], 2),
            (6, ["lanes", "html_store", "samples"], []),
            (7, ["closed"], 0),
            (8, ["writes", 1, "edit", "limit"], 0),
            (13, ["arms", "json_scan", "notice"], "fake"),
        ):
            doc = deepcopy(self.doc)
            row = doc["rows"][i]["rounds"][1]
            for k in path[:-1]:
                row = row[k]
            row[path[-1]] = value
            with self.assertRaises(RuntimeError):
                measured.check(doc)
