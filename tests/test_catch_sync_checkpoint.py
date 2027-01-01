"""Compare the single-reader checkpoint with a complete Source replay on every call."""

import random
from unittest import TestCase

from optional.catch_sync_checkpoint import Checkpoint
from tools import offerwatch_catch_source as seller

wake = seller.wake
SERIES = "Store"
AT = 1_700_000_000


def line(base, end, edits, series=SERIES):
    # Bypass the publisher so invalid transitions reach both validators intact.
    return wake.encode([seller.pages.VERSION, series, base, end, edits]) + b"\n"


def page(tables, series=SERIES):
    return seller.pages.publish(series, tables) + b"\n"


def broken(t, kind):
    """One variation at the join, inside a batch or at the byte boundary."""
    end = t + 4
    values = [
        ["lower", 8],
        ["", 8],
        ["A" * 51, 8],
        ["TEST", 0],
        ["TEST", -1],
        ["TEST", True],
        ["TEST", 1.0],
        ["TEST", 10**12],
        ["TEST", "8"],
        ["MISSING", None],
    ]
    if kind < len(values):
        return line(t, end, [[end, [values[kind]]]])
    changes = [["TEST", 8]]
    return (
        line(t + 1, end, []),
        line(t - 1, end, []),
        line(t, t, []),
        line(t, 10**10, []),
        line(t, end, [[t, changes]]),
        line(t, end, [[end + 1, changes]]),
        line(t, end, [[end, changes], [end, [["TEST", 9]]]]),
        line(t, end, [[t + 1, changes], [end, changes]]),
        line(t, end, [[end, [["Z", 9], ["A", 8]]]]),
        line(t, end, [[end, [["Z", 9], ["Z", 8]]]]),
        line(t, end, [], "Other"),
        line(t, end, [])[:-1],
        line(t, end, []) + b"\n",
        b" " + line(t, end, []),
    )[kind - len(values)]


class CheckpointParity(TestCase):
    def setUp(self):
        self.reader = Checkpoint()

    def compare(self, raw, *, valid=True, series=SERIES, reader=None):
        cached = self.reader if reader is None else reader
        if not valid:
            for fn in (wake.source.metadata, cached):
                with self.assertRaises(ValueError):
                    fn(raw, series)
            return
        expected = wake.source.metadata(raw, series)
        actual = cached(raw, series)
        self.assertEqual(actual, expected)
        return actual

    def test_seeded_growth_and_rejection(self):
        rng = random.Random(2601229)
        # 72 independent streams × 16 accepted revisions and 16 corrupt continuations.
        # Corrected batches follow a rejection on the same reader.
        for stream in range(72):
            t = AT + stream * 1000
            prices = {}
            raw = b""
            for revision in range(16):
                tables = [(t, prices)]
                if revision:
                    for _ in range(rng.randint(1, 5)):
                        prices = prices.copy()
                        for _ in range(rng.randint(0, 4)):
                            key = f"P{rng.randrange(8)}"
                            if rng.randrange(3):
                                prices[key] = rng.choice(
                                    [1, 999_999_999_999, rng.randrange(1, 300000)]
                                )
                            else:
                                prices.pop(key, None)
                        t += rng.randint(1, 5)
                        tables.append((t, prices))
                raw += page(tables)
                with self.subTest(stream=stream, revision=revision):
                    self.compare(raw)
                    kind = (stream * 16 + revision) % 24
                    self.compare(raw + broken(t, kind), valid=False)

    def test_different_byte_replays_all_earlier_pages(self):
        initial = page([(AT, {"BOOK": 100})])
        unchanged = line(AT, AT + 1, [])
        old = initial + unchanged
        self.compare(old)
        edit = line(AT + 1, AT + 2, [[AT + 2, [["BOOK", 200]]]])
        # Only a full replay can tell that setting 200 is now a no-op.
        self.compare(old.replace(b'"BOOK",100', b'"BOOK",200') + edit, valid=False)
        self.compare(old.replace(b'"BOOK"', b'"Book"') + edit, valid=False)
        self.compare(old.replace(b'"BOOK",100', b'"BOOK",101') + edit)
        self.compare(initial)
        self.compare(old + edit)
        self.compare(old + edit, series="Other", valid=False)
        self.compare(old + edit, series="2invalid", valid=False)
        self.compare(page([(AT, {"BOOK": 100})], "Other"), series="Other")
        self.compare(old + edit)

    def test_168_limits_count_original_lines_not_baseline(self):
        raw = page([(AT, {})])
        for i in range(1, 166):
            raw += line(AT + i - 1, AT + i, [])
        self.compare(raw)
        tail = line(AT + 165, AT + 166, []) + line(AT + 166, AT + 167, [])
        too_many = raw + tail + line(AT + 167, AT + 168, [])
        self.compare(too_many, valid=False)
        self.assertEqual(self.compare(raw + tail)["lines"], 168)
        self.compare(too_many, valid=False)
        self.compare(raw + tail)

    def test_out_of_stock_restock_and_batch(self):
        t = AT
        first = page([(t, {"BOOK": 1})])
        deleted = first + line(t, t + 1, [[t + 1, [["BOOK", None]]]])
        self.compare(first)
        self.compare(deleted)
        self.compare(
            deleted + line(t + 1, t + 2, [[t + 2, [["BOOK", None]]]]), valid=False
        )
        events = [[t + i, [["BOOK", i]]] for i in range(2, 130)]
        self.compare(deleted + line(t + 1, t + 129, events), valid=False)
        batch = deleted + line(t + 1, t + 129, events[:-1])
        self.compare(batch)
        self.compare(
            batch + line(t + 129, t + 130, [[t + 130, [["BOOK", 128]]]]), valid=False
        )
        self.compare(batch + line(t + 129, t + 130, [[t + 130, [["BOOK", None]]]]))

    def test_catalogue_limit_is_checked_after_each_event(self):
        previous = {f"P{i:04}": i + 1 for i in range(2000)}
        other = {f"Q{i:04}": i + 1 for i in range(2000)}
        first = page([(AT, previous)])
        self.compare(first)
        overflow = [[AT + 1, [["Q0000", 1]]], [AT + 2, [["P0000", None]]]]
        self.compare(first + line(AT, AT + 2, overflow), valid=False)
        replacement = page([(AT, previous), (AT + 1, other)])
        self.compare(first + replacement)
        self.compare(first + replacement + line(AT + 1, AT + 2, []))

    def test_receipt_mutation_and_independent_readers(self):
        other = Checkpoint()
        a = page([(AT, {"BOOK": 4000})])
        b = page([(AT, {"BOOK": 7000})])
        first = self.compare(a)
        second = self.compare(b, reader=other)
        first.clear()
        second.update(series="Other", lines=-1, end=0, sha256="wrong")
        self.compare(b, reader=other).clear()
        self.compare(a).clear()
        up = line(AT, AT + 1, [[AT + 1, [["BOOK", 7000]]]])
        self.compare(a + up)
        self.compare(b + up, reader=other, valid=False)
        self.compare(b, reader=other)
        self.compare(a + up)

    def test_malformed_tail_never_becomes_a_checkpoint(self):
        first = page([(AT, {})])
        self.compare(first)
        for tail in (
            b"\xff\n",
            b"null\n",
            b"{}\n",
            b'{"a":1,"a":2}\n',
            b"[]\r\n",
            b" " * (wake.source.LIMIT + 1) + b"\n",
        ):
            self.compare(first + tail, valid=False)
        for raw in (b"", None, bytearray(first), first[:-1]):
            self.compare(raw, valid=False)
        self.compare(first + line(AT, 9_999_999_999, []))
