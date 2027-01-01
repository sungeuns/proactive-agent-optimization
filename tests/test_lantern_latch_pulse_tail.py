"""Full-history oracles and byte-level checks for bounded price evidence."""

import unittest
from itertools import product

from tools.lantern_latch_pulse_tail import Window, decode, match

LIMIT = 10**12 - 1


def maxima(paths, seq, depth):
    """Brute force. Test every older observation against its entire suffix."""
    rows = {}
    for i, path in enumerate(paths):
        records = tuple(
            (path[t - 1], t)
            for t in range(seq - 1, max(1, seq - depth) - 1, -1)
            if path[t - 1] > max(path[t:seq])
        )
        if records:
            rows[i] = (path[seq - 1], records)
    return rows


def expected(paths, seq, depth, caps, after):
    """The last above-cap observation fixes the start, including at the anchor."""
    found = {}
    for i, (path, cap) in enumerate(zip(paths, caps, strict=True)):
        if cap is None or path[seq - 1] > cap:
            continue
        last = max((t for t in range(1, seq) if path[t - 1] > cap), default=0)
        if last >= after and seq - last <= depth:
            found[i] = (last + 1, path[seq - 1])
    return found


def wire(*fields):
    """Independent unsigned integer packing for test cases, including overflows."""
    raw = bytearray(b"W")
    for value in fields:
        while value > 127:
            raw.append(128 + value % 128)
            value //= 128
        raw.append(value)
    return bytes(raw)


class TailOracleTest(unittest.TestCase):
    def test_every_short_history_cap_interval_depth_and_anchor(self):
        # 243 products exhaust all five-observation histories over {1, 2, 4}.
        paths = list(product((1, 2, 4), repeat=5))
        for depth in (1, 2, 3, 4, 32):
            window = Window(len(paths), depth)
            for seq, values in enumerate(zip(*paths, strict=True), 1):
                body = window.push(seq, values)
                want = maxima(paths, seq, depth)
                self.assertEqual(decode(seq, len(paths), depth, body), want)
                self.assertEqual(bool(body), bool(want))
                records = sum(len(past) for _, past in want.values())
                self.assertLessEqual(records, len(want) * min(depth, seq - 1))
                self.assertLessEqual(len(body), 12 + 9 * len(want) + 7 * records)
                for cap in (1, 2, 3, 4, None):
                    caps = (cap,) * len(paths)
                    for after in range(1, seq):
                        self.assertEqual(
                            match(seq, depth, caps, body, after),
                            expected(paths, seq, depth, caps, after),
                        )

    def test_repeated_evictions_and_mixed_caps_across_varint_boundary(self):
        paths = [
            tuple(1000 - (t * stride % 91) for t in range(180))
            for stride in (1, 2, 3, 7, 29, 39)
        ]
        caps = (970, None, 950, 942, 930, 916)
        window = Window(len(paths), 32)
        for seq, values in enumerate(zip(*paths, strict=True), 1):
            body = window.push(seq, values)
            self.assertEqual(decode(seq, len(paths), 32, body), maxima(paths, seq, 32))
            if seq > 33:
                for after in (1, seq - 32, seq - 31, seq - 1):
                    self.assertEqual(
                        match(seq, 32, caps, body, after),
                        expected(paths, seq, 32, caps, after),
                    )

    def test_each_emitted_witness_is_needed_by_some_cap(self):
        # For a strict record h at t, cap h-1 includes every later price
        # but excludes h itself, so the only valid origin is t+1.
        path = (900, 500, 700, 700, 300, 500, 100, 200, 100)
        window = Window(1, 8)
        for seq, price in enumerate(path, 1):
            body = window.push(seq, [price])
        _, records = decode(9, 1, 8, body)[0]
        self.assertEqual(records, ((200, 8), (500, 6), (700, 4), (900, 1)))
        for high, t in records:
            self.assertEqual(match(9, 8, (high - 1,), body, 1), {0: (t + 1, 100)})
            if t + 1 < 9:
                self.assertEqual(match(9, 8, (high - 1,), body, t + 1), {})

    def test_quiet_recovery_reentry_and_expiry_boundary(self):
        window = Window(2, 3)
        self.assertEqual(window.push(1, [120, 90]), b"")
        window.push(2, [100, 110])
        window.push(3, [99, 100])
        repeated = window.push(4, [99, 100])
        self.assertEqual(
            match(4, 3, (100, 100), repeated, 1), {0: (2, 99), 1: (3, 100)}
        )
        self.assertEqual(match(4, 3, (100, 100), repeated, 2), {1: (3, 100)})
        self.assertEqual(match(4, 3, (100, 100), repeated, 3), {})
        self.assertEqual(match(4, 3, (None, 100), repeated, 1), {1: (3, 100)})
        later = window.push(5, [99, 100])
        self.assertEqual(match(5, 3, (100, 100), later, 1), {1: (3, 100)})
        self.assertEqual(window.push(6, [100, 100]), b"")


class TailWireTest(unittest.TestCase):
    def test_exact_wire_gaps_deltas_and_absolute_ages(self):
        w = Window(3, 3)
        for seq, values in enumerate(
            ((160, 5, 7), (125, 6, 10), (145, 6, 10), (10, 7, 9)), 1
        ):
            body = w.push(seq, values)
        # 10 -> 145 (+135 at age 1) -> 160 (+15 at age 3).
        self.assertEqual(
            body,
            b"W\x04\x03\x03\x02\x00\x0a\x02\x87\x01\x01\x0f\x03\x02\x09\x01\x01\x01",
        )
        self.assertEqual(
            decode(4, 3, 3, body), {0: (10, ((145, 3), (160, 1))), 2: (9, ((10, 3),))}
        )

    def test_retained_wire_cost_saturates_and_silence_costs_nothing(self):
        # One-byte increments and ages yield exactly two bytes per record.
        for depth in (1, 4, 32):
            window = Window(1, depth)
            for seq in range(1, 161):
                body = window.push(seq, [20000 - seq])
                if seq == 1:
                    self.assertEqual(body, b"")
                    continue
                count = min(depth, seq - 1)
                self.assertEqual(len(body), 5 + int(seq >= 128) + 5 + 2 * count)
                self.assertEqual(len(decode(seq, 1, depth, body)[0][1]), count)
            self.assertEqual(window.push(161, [20000]), b"")

    def test_maximum_width_multibyte_counts_indices_and_prices(self):
        window = Window(2000, 1)
        window.push(1, [LIMIT] * 2000)
        body = window.push(2, [1] * 2000)
        # Header + each index + (current, count, six-byte increase, age).
        self.assertEqual(len(body), 7 + 128 + 2 * (2000 - 128) + 9 * 2000)
        self.assertEqual(decode(2, 2000, 1, body)[1999], (1, ((LIMIT, 1),)))
        caps = tuple(None if i % 2 else LIMIT - 1 for i in range(2000))
        self.assertEqual(
            match(2, 1, caps, body, 1), {i: (2, 1) for i in range(0, 2000, 2)}
        )
        self.assertEqual(
            decode(LIMIT, 1, 1, wire(LIMIT, 1, 1, 1, 0, 1, 1, 1, 1)),
            {0: (1, ((2, LIMIT - 1),))},
        )

    def test_invalid_push_is_atomic_and_input_is_not_retained_by_reference(self):
        w = Window(2, 2)
        values = [130, 105]
        for seq in (True, 0, 2, 1.0, None):
            with self.assertRaises(ValueError):
                w.push(seq, values)
        w.push(1, values)
        values[0] = 5
        for seq in (1, 3, 2.0, False):
            with self.assertRaises(ValueError):
                w.push(seq, [99, 99])
        for bad in (
            None,
            [],
            [1],
            [1, 2, 3],
            {0: 1, 1: 2},
            [500, 0],
            [1, True],
            [1, 1.0],
            [1, LIMIT + 1],
        ):
            with self.assertRaises(ValueError):
                w.push(2, bad)
        body = w.push(2, [90, 90])
        self.assertEqual(
            decode(2, 2, 2, body), {0: (90, ((130, 1),)), 1: (90, ((105, 1),))}
        )

    def test_reject_noncanonical_truncated_or_impossible_rows_even_unwatched(self):
        good = wire(4, 2, 2, 1, 0, 7, 2, 5, 1, 4, 2)
        self.assertEqual(decode(4, 2, 2, good), {0: (7, ((12, 3), (16, 2)))})
        # Every field in this fixture is one byte. Try overlong forms everywhere.
        malformed = [good[:i] for i in range(1, len(good))]
        malformed.extend(
            good[:i] + bytes((good[i] + 128, 0)) + good[i + 1 :]
            for i in range(1, len(good))
        )
        malformed.extend(
            (
                b"X" + good[1:],
                good + b"\x00",
                b"W" + b"\x80" * 7,
                bytearray(good),
                wire(4, 2, 2, 0),
                wire(4, 2, 2, 3),
                wire(4, 2, 2, 1, 2, 7, 1, 1, 1),
                wire(4, 2, 2, 1, 0, 0, 1, 1, 1),
                wire(4, 2, 2, 1, 0, 7, 0),
                wire(4, 2, 2, 1, 0, 7, 1, 0, 1),
                wire(4, 2, 2, 1, 0, 7, 1, 1, 0),
                wire(4, 2, 2, 1, 0, 7, 1, 1, 3),
                wire(4, 2, 2, 1, 0, 7, 2, 1, 2, 1, 1),
                wire(4, 2, 2, 1, 0, 7, 2, 1, 1, 1, 1),
                wire(4, 2, 2, 1, 0, 7, 3, 1, 1, 1, 2, 1, 3),
                wire(4, 2, 2, 1, 0, LIMIT, 1, 1, 1),
                wire(4, 2, 2, 1, 0, LIMIT - 1, 2, 1, 1, 1, 2),
                wire(4, 2, 2, 1, 0, LIMIT + 1, 1, 1, 1),
                wire(4, 2, 2, 2, 0, 7, 1, 1, 1, 0, 6, 1, 1, 1),
                wire(4, 2, 2, 2, 1, 7, 1, 1, 1, 0, 6, 1, 1, 1),
            )
        )
        for body in malformed:
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    decode(4, 2, 2, body)
                with self.assertRaises(ValueError):
                    match(4, 2, (None, None), body, 1)
        for seq, size, depth in ((3, 2, 2), (4, 1, 2), (4, 2, 3)):
            with self.assertRaises(ValueError):
                decode(seq, size, depth, good)
        with self.assertRaises(ValueError):
            decode(2, 2, 2, wire(2, 2, 2, 1, 0, 1, 1, 1, 2))

    def test_strict_limits_even_on_silence(self):
        for size, depth in (
            (0, 1),
            (True, 1),
            (1, False),
            (1, 0),
            (1, 33),
            (2001, 1),
            (1.0, 1),
            (1, 2.0),
        ):
            with self.assertRaises(ValueError):
                Window(size, depth)
            with self.assertRaises(ValueError):
                decode(1, size, depth, b"")
        for seq in (0, True, 2.0, LIMIT + 1):
            with self.assertRaises(ValueError):
                decode(seq, 1, 1, b"")
        for caps in ((), (0,), (-1,), (True,), ("1",), (1.0,), (1,) * 2001, None):
            with self.assertRaises(ValueError):
                match(2, 1, caps, b"", 1)
        for after in (0, True, 2, 3, 1.0, None):
            with self.assertRaises(ValueError):
                match(2, 1, (1,), b"", after)
        for body in (None, bytearray(), 1, ""):
            with self.assertRaises(ValueError):
                decode(2, 1, 1, body)
