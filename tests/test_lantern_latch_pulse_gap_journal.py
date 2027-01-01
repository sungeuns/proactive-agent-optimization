"""Compare a product-change journal with a full snapshot oracle."""

import itertools
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_gap as gap
from tools import lantern_latch_pulse_gap_events as journal

HEAD = b"row,observed_at,id,before_total,after_total\n"
WHEN = datetime(2025, 1, 1, tzinfo=UTC)


def stamp(t):
    return (WHEN + timedelta(seconds=t)).strftime("%Y-%m-%dT%H:%M:%SZ")


def snapshot(t, prices, fee=4, color="blue"):
    return (
        "id,price,shipping,availability,observed_at,color\n"
        + "".join(
            f"{k},{v - fee} KRW,KR:::{fee} KRW,in_stock,{stamp(t)},{color}\n"
            for k, v in prices.items()
        )
    ).encode()


def edits(*rows):
    return (
        HEAD
        + "".join(
            f"{i},{stamp(t)},{k},{x} KRW,{y} KRW\n"
            for i, (t, k, x, y) in enumerate(rows, 1)
        ).encode()
    )


def emit(rows, *, first=1):
    opening, closing = rows[0], rows[-1]
    changes = []
    for (_, prior), (at, prices) in itertools.pairwise(rows):
        for k in reversed(prices):
            if prior[k] != prices[k]:
                changes.append((at, k, prior[k], prices[k]))
    return journal.build(
        "shop",
        first,
        len(changes),
        snapshot(*opening),
        edits(*changes),
        snapshot(*closing),
    )


class JournalTest(unittest.TestCase):
    def test_every_path_through_seven_seconds(self):
        for length in range(2, 8):
            for prices in itertools.product((99, 100, 101), repeat=length):
                track = [(i, {"P": v}) for i, v in enumerate(prices)]
                full = [
                    snapshot(i, items)
                    for i, items in track
                    if i in (0, length - 1) or prices[i] != prices[i - 1]
                ]
                self.assertEqual(emit(track), gap.build("shop", 1, full))

    def test_multiple_changes_one_second_and_last_price_only(self):
        rows = [
            (0, {"A": 99, "B": 101}),
            (1, {"A": 110, "B": 100}),
            (2, {"A": 99, "B": 100}),
            (3, {"A": 99, "B": 120}),
        ]
        direct = emit(rows)
        d = json.loads(direct)["doc"]
        self.assertEqual(d["last"][0], 4)
        self.assertEqual(d["high"], {"A": 110, "B": 101})
        self.assertEqual(gap.merge([emit(rows[:2]), emit(rows[1:], first=2)]), direct)
        self.assertEqual(gap.build("shop", 1, [snapshot(*r) for r in rows]), direct)

    def test_retained_quiet_checkpoint(self):
        rows = [(0, {"A": 99}), (2, {"A": 99}), (7, {"A": 99})]
        single = emit(rows)
        split = gap.merge([emit(rows[:2]), emit(rows[1:], first=2)])
        self.assertNotEqual(split, single)
        self.assertEqual(split, gap.build("shop", 1, [snapshot(*r) for r in rows]))
        self.assertEqual(json.loads(split)["doc"]["last"][0], 3)
        self.assertEqual(json.loads(single)["doc"]["last"][0], 2)

    def test_stable_catalog_changing_fees_and_two_limits(self):
        start = snapshot(0, {"P": 99}, fee=4)
        end = snapshot(10, {"P": 99}, fee=5)
        events = edits((3, "P", 99, 110), (8, "P", 110, 99))
        document = journal.build("shop", 3, 2, start, events, end)
        self.assertEqual(
            document,
            gap.build(
                "shop", 3, [start, snapshot(3, {"P": 110}), snapshot(8, {"P": 99}), end]
            ),
        )
        with tempfile.TemporaryDirectory() as folder:
            for cap, expected in ((100, ["P"]), (110, [])):
                path = Path(folder).resolve() / str(cap)
                gap.enroll(path, "shop", 3, {"P": cap}, start)
                with self.assertRaises(ValueError):
                    gap.review(path, 5, document)
                self.assertEqual(gap.status(path)["through"], 3)
                self.assertEqual(gap.review(path, 6, document)["new"], expected)
                self.assertEqual(gap.review(path, 6, document)["new"], [])
                self.assertEqual(sorted(gap.status(path)["pending"]), expected)

    def test_reject_partial_invalid_and_reordered_evidence(self):
        start = snapshot(0, {"A": 99, "B": 100})
        end = snapshot(5, {"A": 99, "B": 100})
        good = edits((2, "A", 99, 110), (4, "A", 110, 99))
        two = journal.build("shop", 1, 2, start, good, end)
        self.assertEqual(
            journal.build("shop", 1, 2, start, good.replace(b"\n", b"\r\n"), end), two
        )
        self.assertEqual(journal.build("shop", 1, 2, start, good.rstrip(), end), two)
        self.assertEqual(
            journal.build(
                "shop", 1, 2, start, good.replace(b"00:00:04Z", b"09:00:04+0900"), end
            ),
            two,
        )
        errors = [
            b"",
            HEAD,
            good[:-10],
            good + b"\n",
            good + b"\r",
            b"\xef\xbb\xbf" + good,
            b"x" * 128 + b"\n" + good,
            good + b"\xff",
            good.replace(b"1,", b"01,", 1),
            good.replace(b"\n2,", b"\n1,"),
            good.replace(b"\n2,", b"\n3,"),
            good.replace(b"99 KRW", b"99.00 KRW"),
            good.replace(b"99 KRW", b"099 KRW"),
            good.replace(b"99 KRW", b"99 USD"),
            good.replace(b"A,", b"C,"),
            good.replace(b"110 KRW", b"0 KRW"),
            good.replace(b"110 KRW", b"1000000000000 KRW"),
            good.replace(b"110 KRW", b"99 KRW"),
            good.replace(b"00:00:02Z", b"00:00:00Z"),
            good.replace(b"00:00:04Z", b"00:00:06Z"),
            good.replace(b"00:00:04Z", b"09:00:02+09:00"),
            good.replace(b"00:00:04Z", b"00:00:01Z"),
            good.replace(b"00:00:04Z", b"00:00:04"),
            edits((2, "A", 100, 110), (4, "A", 110, 99)),
            edits((2, "A", 99, 110), (4, "A", 111, 99)),
            edits((2, "A", 99, 110), (4, "A", 110, 90)),
        ]
        for bad in errors:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                journal.build("shop", 1, 2, start, bad, end)
        for n in (False, True, -1, 1, 3, 500001, 2.0, "2"):
            with self.assertRaises(ValueError):
                journal.build("shop", 1, n, start, good, end)
        for bad_end in (
            start,
            snapshot(5, {"A": 99}),
            snapshot(5, {"A": 99, "B": 100}, color="red"),
        ):
            with self.assertRaises(ValueError):
                journal.build("shop", 1, 2, start, good, bad_end)
        with (
            patch.object(journal, "MAX_BYTES", len(good) - 1),
            self.assertRaises(ValueError),
        ):
            journal.build("shop", 1, 2, start, good, end)
        with self.assertRaises(ValueError):
            journal.build("shop", 10**12 - 3, 2, start, good, end)
        self.assertEqual(
            json.loads(journal.build("shop", 10**12 - 4, 2, start, good, end))["doc"][
                "last"
            ][0],
            10**12 - 1,
        )

    def test_simultaneous_edits_with_omitted_roundtrip(self):
        items = {"A": 99, "B": 99}
        start = snapshot(0, items)
        end = snapshot(3, items)
        all_edits = edits(
            (1, "B", 99, 111), (1, "A", 99, 110), (2, "A", 110, 99), (2, "B", 111, 99)
        )
        shortened = edits((1, "B", 99, 111), (2, "B", 111, 99))
        complete = journal.build("shop", 1, 4, start, all_edits, end)
        with self.assertRaises(ValueError):
            journal.build("shop", 1, 4, start, shortened, end)
        partial = journal.build("shop", 1, 2, start, shortened, end)
        full, missing = [json.loads(d)["doc"] for d in (complete, partial)]
        self.assertEqual(full["last"], missing["last"])
        self.assertEqual((full["high"]["A"], missing["high"]["A"]), (110, 99))

    def test_large_simultaneous_group_and_long_sku(self):
        before = {str(k).zfill(50): 99 for k in range(2000)}
        after = dict.fromkeys(before, 10**12 - 1)
        rows = [(0, before), (2, after), (5, before)]
        self.assertEqual(emit(rows), gap.build("shop", 1, [snapshot(*r) for r in rows]))
