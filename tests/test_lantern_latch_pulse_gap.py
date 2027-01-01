"""Independent crossing scan and durable private review of public price ranges."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from itertools import pairwise, product
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_gap as g

SERIES = "Example"
MAX = 10**12 - 1
CAP = 100


def sheet(t, price, fee=4, color="blue", end=None):
    when = (datetime(2025, 1, 1, tzinfo=UTC) + timedelta(seconds=t)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    prices = price if isinstance(price, dict) else {"BOOK": price}
    lines = [
        "id,price,shipping,availability,observed_at,color,sale_price,sale_price_effective_date"
    ]
    for key, total in prices.items():
        unit = total - fee
        sale = f"{unit} KRW" if end else ""
        period = f"2025-01-01T00:00:00Z/{end}" if end else ""
        lines.append(
            f"{key},{unit + 10 if end else unit} KRW,KR:::{fee} KRW,in_stock,{when},{color},{sale},{period}"
        )
    return ("\n".join(lines) + "\n").encode()


@lru_cache(maxsize=2048)
def summary(first, values):
    return g.build(SERIES, first, (sheet(t, v) for t, v in enumerate(values, first)))


def envelope(doc):
    return p.encode({"doc": doc, "stamp": p.digest(doc)})


def scan(prices, prior, through):
    """Walk each adjacent change, remembering if a live run is newly observed."""
    active = prior
    entered = False
    for previous, current in pairwise(prices):
        if current > CAP:
            active = None
            entered = False
        elif previous > CAP:
            active = through
            entered = True
    pending = (
        {} if active is None else {"BOOK": {"total": prices[-1], "seen_at": active}}
    )
    return (["BOOK"] if entered else []), pending


class RangeSemantics(unittest.TestCase):
    def compare(self, prices, after, prior, doc):
        state = {"caps": {"BOOK": CAP}, "prices": {"BOOK": prices[0]}, "pending": {}}
        if prior is not None:
            state["pending"] = {"BOOK": {"total": prices[0], "seen_at": prior}}
        expected, waiting = scan(prices, prior, after + len(prices) - 1)
        self.assertEqual(g._advance(state, doc), expected)
        self.assertEqual(state["pending"], waiting)
        return waiting.get("BOOK", {}).get("seen_at")

    def test_every_small_path_and_each_possible_overlap(self):
        for length in range(2, 7):
            for prices in product((99, 100, 101), repeat=length):
                whole = summary(7, prices)
                doc = json.loads(whole)["doc"]
                self.assertEqual(doc["prices"], {"BOOK": prices[-1]})
                self.assertEqual(doc["high"], {"BOOK": max(prices[:-1])})
                self.assertEqual(whole, envelope(doc))
                histories = (None, 4) if prices[0] <= CAP else (None,)
                for prior in histories:
                    self.compare(prices, 7, prior, doc)
                for j in range(1, length - 1):
                    left, right = (
                        summary(7, prices[: j + 1]),
                        summary(7 + j, prices[j:]),
                    )
                    self.assertEqual(g.merge(iter((left, right))), whole)
                    a, b = json.loads(left)["doc"], json.loads(right)["doc"]
                    for prior in histories:
                        seen = self.compare(prices[: j + 1], 7, prior, a)
                        self.compare(prices[j:], 7 + j, seen, b)

    def test_multiple_products_are_sorted_once_even_after_a_long_gap(self):
        rows = [
            sheet(
                i,
                {
                    "TEA": 120 if i < 65 else 95,
                    "BOOK": 110 if i in (43, 55) else 99,
                    "BAG": 101 if i == 12 else 100,
                },
            )
            for i in range(1, 69)
        ]
        expected = g.build(SERIES, 1, iter(rows))
        parts = [g.build(SERIES, i + 1, rows[i : i + 2]) for i in range(len(rows) - 1)]
        self.assertEqual(g.merge(iter(parts)), expected)
        left = g.merge(parts[:32])
        right = g.merge(parts[32:])
        self.assertEqual(g.merge([left, right]), expected)
        doc = json.loads(expected)["doc"]
        self.assertEqual(
            set(doc), {"v", "series", "identity", "first", "last", "high", "prices"}
        )
        self.assertEqual((doc["first"][0], doc["last"][0]), (1, 68))
        self.assertEqual(doc["high"], {"TEA": 120, "BOOK": 110, "BAG": 101})
        state = {
            "caps": {"BOOK": 100, "BAG": 100},
            "prices": {"TEA": 120, "BOOK": 99, "BAG": 100},
            "pending": {},
        }
        self.assertEqual(g._advance(state, doc), ["BAG", "BOOK"])
        self.assertEqual(set(state["pending"]), {"BAG", "BOOK"})

    def test_term_change_at_boundary_breaks_link_even_at_the_same_total(self):
        end = "2025-01-05T00:00:00Z"
        middle = sheet(2, 99, end=end)
        left = g.build(SERIES, 1, [sheet(1, 101), middle])
        for bad in (
            sheet(2, 99),
            sheet(2, 99, fee=5, end=end),
            sheet(2, 99, end="2025-01-06T00:00:00Z"),
            sheet(2, 99, color="red", end=end),
            sheet(2, 98, end=end),
            sheet(3, 99, end=end),
        ):
            suffix = g.build(
                SERIES,
                2,
                [bad, sheet(4, 99, color="red" if b",red," in bad else "blue")],
            )
            with self.assertRaises(ValueError):
                g.merge([left, suffix])
        final = sheet(4, 99, end="2025-01-06T00:00:00Z")
        self.assertEqual(
            g.merge([left, g.build(SERIES, 2, [middle, final])]),
            g.build(SERIES, 1, [sheet(1, 101), middle, final]),
        )

    def test_merge_rejects_missing_skipped_reversed_and_forged_ranges(self):
        a = summary(1, (99, 102, 100))
        b = summary(3, (100, 99, 95))
        other = g.build("Elsewhere", 3, [sheet(3, 100), sheet(4, 99)])
        for invalid in (
            [],
            [a],
            [b, a],
            [a, other],
            [a, summary(2, (102, 100, 99))],
            [a, summary(4, (100, 99))],
            [a, b + b],
            [a, b"{}"],
            [a, b" " * 2**21 + b],
        ):
            with self.assertRaises(ValueError):
                g.merge(invalid)
        for piece, new_high in ((b, 99), (summary(3, (100, 99)), 101)):
            doc = json.loads(piece)["doc"]
            doc["high"]["BOOK"] = new_high
            with self.assertRaises(ValueError):
                g.merge([a, envelope(doc)])

    def test_builder_limits_and_observation_contract(self):
        latest = sheet(2, 99)
        first = sheet(1, 101)
        for bad_ordinal in (0, True, 1.0, MAX, MAX + 1):
            with self.assertRaises(ValueError):
                g.build(SERIES, bad_ordinal, [first, latest])
        self.assertEqual(
            json.loads(g.build(SERIES, MAX - 1, [first, latest]))["doc"]["last"][0], MAX
        )
        for rows in (
            [],
            [first],
            [first, first],
            [latest, first],
            [first, latest.replace(b"2025-", b"2099-")],
            [first, latest.replace(b"02Z", b"02.5Z")],
            [first, latest.replace(b"in_stock", b"out_of_stock")],
            [first, latest.replace(b"BOOK", b"TEA")],
            [first, latest.replace(b"blue", b"green")],
            [first, sheet(2, MAX + 1)],
            [first, bytearray(latest)],
            [first, b"x" * (4 * 1024 * 1024 + 1)],
        ):
            with self.assertRaises(ValueError):
                g.build(SERIES, 1, iter(rows))
        prices = {f"K{i}": 50 for i in range(2000)}
        full = g.build(SERIES, 1, [sheet(1, prices), sheet(2, prices)])
        self.assertEqual(len(json.loads(full)["doc"]["prices"]), 2000)
        prices["EXTRA"] = 50
        with self.assertRaises(ValueError):
            g.build(SERIES, 1, [sheet(1, prices), sheet(2, prices)])

    def test_cumulative_byte_budget_and_order_of_stream_consumption(self):
        self.assertEqual((g.MAX_BUILD, g.MAX_JSON), (64 * 1024**2, 2 * 1024**2))
        a, b = sheet(1, 99), sheet(2, 101)
        # Reduce only the byte ceiling to exercise the same running check.
        with patch.object(g, "MAX_BUILD", len(a) + len(b)):
            self.assertEqual(g.build(SERIES, 1, iter([a, b])), summary(1, (99, 101)))
            with self.assertRaises(ValueError):
                g.build(SERIES, 1, iter([a, b, sheet(3, 100)]))

        def interrupted():
            yield a
            yield b"bad sheet"
            self.fail("builder read past an invalid observation")

        with self.assertRaises(ValueError):
            g.build(SERIES, 1, interrupted())

        left = summary(1, (99, 101))
        right = summary(2, (101, 99))
        padded = right.ljust(g.MAX_JSON + 1, b" ")
        self.assertEqual(json.loads(padded), json.loads(right))
        with self.assertRaises(ValueError):
            g.merge([left, padded])


class Transactions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.root / "agent.db"
        self.initial = sheet(1, 99)
        self.caps = {"BOOK": 100}
        self.start = g.enroll(self.path, SERIES, 1, self.caps, self.initial)
        self.first = summary(1, (99, 110, 99))
        self.follow = summary(3, (99, 98))

    def assert_private(self, result):
        self.assertIs(result["may_display"], False)
        self.assertIs(result["sent"], False)

    def test_enrollment_requires_valid_caps_and_a_separate_device_role(self):
        path = self.root / "existing.db"
        for caps in (
            {},
            {"BOOK": True},
            {"BOOK": 0},
            {"BOOK": MAX + 1},
            {"OTHER": 100},
        ):
            with self.assertRaises(ValueError):
                g.enroll(path, SERIES, 1, caps, self.initial)
            self.assertFalse(path.exists())
        p.create(path, "agent", {"pending": {}, "through": 1})
        before = path.read_bytes()
        with self.assertRaises((FileExistsError, ValueError)):
            g.enroll(path, SERIES, 1, self.caps, self.initial)
        for op, args in ((g.status, ()), (g.review, (3, self.first)), (g.withdraw, ())):
            with self.assertRaises(ValueError):
                op(path, *args)
            self.assertEqual(path.read_bytes(), before)

    def test_conflicting_reviews_commit_one_complete_version(self):
        variants = (self.first, summary(1, (99, 100, 99)))
        gate = Barrier(2)

        def attempt(raw):
            gate.wait(timeout=5)
            try:
                return g.review(self.path, 3, raw)
            except ValueError:
                return None

        with ThreadPoolExecutor(2) as workers:
            outcomes = list(workers.map(attempt, variants))
        self.assertEqual(outcomes.count(None), 1)
        winner = 1 - outcomes.index(None)
        accepted = outcomes[winner]
        self.assertEqual(accepted["new"], [] if winner else ["BOOK"])
        self.assertEqual(g.status(self.path)["pending"], accepted["pending"])
        self.assertEqual(
            g.review(self.path, 3, variants[winner])["status"], "duplicate"
        )
        with self.assertRaises(ValueError):
            g.review(self.path, 3, variants[1 - winner])

    def test_recover_duplicate_ack_and_renewal(self):
        self.assertEqual(self.start["status"], "enrolled")
        self.assertEqual(self.start["pending"], {})
        self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        self.assert_private(self.start)
        update = g.review(self.path, 3, self.first)
        self.assert_private(update)
        self.assertEqual(update["new"], ["BOOK"])
        self.assertEqual(update["pending"], {"BOOK": {"total": 99, "seen_at": 3}})
        receipt = update["receipt"]
        self.assertIsInstance(receipt, str)
        before = g.status(self.path)
        self.assert_private(before)
        self.assertEqual(before["status"], "saved")
        self.assertEqual(before["receipt"], receipt)
        replay = g.review(self.path, 3, self.first)
        self.assertEqual((replay["status"], replay["new"]), ("duplicate", []))
        self.assertEqual(g.status(self.path), before)
        for _ in range(2):
            ack = g.ack(self.path, 3, receipt)
            self.assert_private(ack)
            self.assertEqual((ack["status"], ack["pending"]), ("acknowledged", {}))
        saved = g.status(self.path)
        self.assertEqual(g.review(self.path, 3, self.first)["status"], "duplicate")
        self.assertEqual(g.status(self.path), saved)
        self.assertEqual(g.review(self.path, 4, self.follow)["pending"], {})
        next_run = g.review(self.path, 6, summary(4, (98, 101, 100)))
        self.assertEqual(next_run["pending"], {"BOOK": {"total": 100, "seen_at": 6}})

    def test_stale_ack_and_receipt_from_another_device_rejected(self):
        other = self.root / "other.db"
        g.enroll(other, SERIES, 1, self.caps, self.initial)
        one = g.review(self.path, 3, self.first)
        two = g.review(other, 3, self.first)
        self.assertNotEqual(one["receipt"], two["receipt"])
        for seq, key in (
            (3, two["receipt"]),
            (2, one["receipt"]),
            (3, None),
            (3, ""),
            (True, one["receipt"]),
        ):
            with self.assertRaises(ValueError):
                g.ack(self.path, seq, key)
            self.assertEqual(g.status(self.path)["pending"], one["pending"])
        fresh = g.review(self.path, 4, self.follow)
        self.assertEqual(fresh["new"], [])
        self.assertEqual(fresh["pending"], {"BOOK": {"total": 98, "seen_at": 3}})
        self.assertNotEqual(fresh["receipt"], one["receipt"])
        for through in (3, 4):
            with self.assertRaises(ValueError):
                g.ack(self.path, through, one["receipt"])
        self.assertEqual(g.status(self.path)["pending"], fresh["pending"])
        self.assertEqual(g.review(self.path, 5, summary(4, (98, 101)))["pending"], {})

    def test_invalid_links_and_payloads_preserve_pending_and_cursor(self):
        g.review(self.path, 3, self.first)
        before = self.path.read_bytes()
        good = summary(3, (99, 110, 99))
        doc = json.loads(good)["doc"]
        bad = [
            b"",
            b"{",
            good[:-1],
            good.replace(b'"v":1', b'"v":1,"v":1'),
            good.replace(b'"BOOK":110', b'"BOOK":109'),
            g.build(SERIES, 3, [sheet(3, 99, fee=5), sheet(4, 110), sheet(5, 99)]),
            g.build("Other", 3, [sheet(3, 99), sheet(4, 110), sheet(5, 99)]),
        ]
        for changes in (
            {"v": True},
            {"high": {"BOOK": 98}},
            {"high": {"BOOK": 0}},
            {"high": {"BOOK": 1.5}},
            {"high": {"BOOK": 110, "EXTRA": 5}},
            {"prices": {"BOOK": 98}},
            {"identity": "0" * 64},
            {"extra": True},
        ):
            bad.append(envelope(doc | changes))
        for field, index, value in (
            ("first", 1, doc["first"][1] + 1000),
            ("last", 1, doc["first"][1]),
            ("last", 1, doc["last"][1] + 1),
            ("last", 3, "f" * 64),
        ):
            altered = deepcopy(doc)
            altered[field][index] = value
            bad.append(envelope(altered))
        for seq, raw in [(5, item) for item in bad] + [
            (4, good),
            (5.0, good),
            (3, summary(1, (99, 98, 99))),
            (5, summary(4, (98, 99))),
            (3, summary(2, (110, 99))),
        ]:
            with self.subTest(seq=seq, raw=raw[:30]), self.assertRaises(ValueError):
                g.review(self.path, seq, raw)
            self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(g.review(self.path, 5, good)["pending"]["BOOK"]["seen_at"], 5)

    def test_concurrent_resumption_and_old_ack_cannot_clear_newer_work(self):
        barrier = Barrier(4)

        def consume():
            barrier.wait(timeout=5)
            return g.review(self.path, 3, self.first)

        with ThreadPoolExecutor(4) as pool:
            replies = [job.result() for job in [pool.submit(consume) for _ in range(4)]]
        self.assertCountEqual(
            [r["status"] for r in replies], ["updated"] + ["duplicate"] * 3
        )
        self.assertEqual(sum(len(r["new"]) for r in replies), 1)
        receipt = g.status(self.path)["receipt"]
        fresh = summary(3, (99, 101, 99))
        with ThreadPoolExecutor(2) as pool:
            old = pool.submit(g.ack, self.path, 3, receipt)
            renewed = pool.submit(g.review, self.path, 5, fresh)
            self.assertEqual(renewed.result()["new"], ["BOOK"])
            try:
                self.assertEqual(old.result()["status"], "acknowledged")
            except ValueError:
                pass
        self.assertEqual(
            g.status(self.path)["pending"], {"BOOK": {"total": 99, "seen_at": 5}}
        )

    def test_closed_device_never_reopens_or_accepts_a_new_enrollment(self):
        g.review(self.path, 3, self.first)
        for result in (
            g.withdraw(self.path),
            g.status(self.path),
            g.review(self.path, 4, self.follow),
            g.withdraw(self.path),
        ):
            self.assert_private(result)
            self.assertEqual(
                (result["through"], result["status"], result["pending"]),
                (3, "withdrawn", {}),
            )
            self.assertIsNone(result["receipt"])
        with self.assertRaises((FileExistsError, ValueError)):
            g.enroll(self.path, SERIES, 1, self.caps, self.initial)
        self.assertEqual(g.status(self.path)["status"], "withdrawn")
