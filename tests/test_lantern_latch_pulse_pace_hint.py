"""Independent framing, saturation and match checks for the offline hint codec."""

import unittest
from itertools import product

from tools.lantern_latch_pulse_pace_hint import encode, match

MODES = ("bell", "items", "band", "range")
LIMIT = 10**12 - 1


class DeclineHints(unittest.TestCase):
    def test_exact_framing_and_watch_subsets(self):
        initial = (120, 120, 120, 120)
        old = [100, 5, 152, 9]
        new = [89, 5, 149, 10]
        expected = {
            "bell": b"B\x80\x01",
            "items": b"I\x80\x01\x02\x00\x02",
            "band": b"D\x80\x01\x02\x00\x89\x02\xef",
            "range": b"R\x80\x01\x02\x00\x59\x64\x02\x95\x01\x98\x01",
        }
        for mode, raw in expected.items():
            self.assertEqual(encode(mode, 128, initial, old, new), raw)
            self.assertEqual(
                match(mode, 128, initial, [89, 4, 151, 8], raw),
                1 if mode == "bell" else 2,
            )
            self.assertEqual(
                match(mode, 128, initial, [None] * 4, raw), int(mode == "bell")
            )
            self.assertEqual(match(mode, 128, initial, (99, None, None, None), raw), 1)
            self.assertEqual(encode(mode, 128, initial, new, [89, 6, 150, 10]), b"")
            self.assertEqual(match(mode, 128, initial, old, b""), 0)

    def test_grid_never_excludes_a_true_crossing(self):
        for first, old, new in product(
            (1, 12, 13, 25, 120, LIMIT),
            (2, 9, 10, 15, 16, 17, 31, 100, 151, LIMIT),
            (1, 2, 10, 14, 15, 16, 30, 99, 150, LIMIT - 1),
        ):
            initial = [first]
            encoded = {mode: encode(mode, 1, initial, [old], [new]) for mode in MODES}
            for cap in {1, new, old - 1, old, old + 1, 15, 16, 30, 50, 99, LIMIT}:
                exact = new <= cap < old
                width = (first + 11) // 12
                band = new < old and min(15, new // width) <= min(
                    15, cap // width
                ) <= min(15, (old - 1) // width)
                values = [
                    match(mode, 1, initial, [cap], encoded[mode]) for mode in MODES
                ]
                self.assertEqual(
                    values, [int(new < old), int(new < old), int(band), int(exact)]
                )
                self.assertGreaterEqual(values[2], values[3])

    def test_upper_limit_and_multibyte_item_ids_and_counts(self):
        prices = [LIMIT] * 2000
        now = [LIMIT - 1] * 2000
        caps = [LIMIT - 1 if i % 2 else None for i in range(2000)]
        for mode in MODES:
            raw = encode(mode, LIMIT, prices, prices, now)
            self.assertEqual(
                match(mode, LIMIT, prices, caps, raw), 1 if mode == "bell" else 1000
            )
            if mode != "bell":
                self.assertEqual(raw[7:9], b"\xd0\x0f")
        ids = encode("items", 127, prices, prices, now)
        self.assertTrue(ids.endswith(b"\xcf\x0f"))
        self.assertEqual(len(ids), 4 + 128 + 2 * (2000 - 128))

    def test_truncation_trailing_data_wrong_tag_or_observation(self):
        data = [120] * 3
        for mode in MODES:
            raw = encode(mode, 16384, data, [200, 200, 400], [1, 150, 399])
            for fragment in [raw[:i] for i in range(1, len(raw))] + [
                raw + b"\x00",
                b"?" + raw[1:],
            ]:
                with self.assertRaises(ValueError):
                    match(mode, 16384, data, [None] * 3, fragment)
            with self.assertRaises(ValueError):
                match(mode, 16383, data, data, raw)
            with self.assertRaises(ValueError):
                match("items" if mode == "bell" else "bell", 16384, data, data, raw)

    def test_invalid_frames_fail_even_with_no_watches(self):
        for mode, raw in (
            ("bell", b"B\x81\x00"),
            ("bell", b"B\xff\xff\xff\xff\xff\xff\x01"),
            ("items", b"I\x01\x00"),
            ("items", b"I\x01\x81\x00\x00"),
            ("items", b"I\x01\x01\x80\x00"),
            ("items", b"I\x01\x01\x02"),
            ("items", b"I\x01\x02\x01\x01"),
            ("items", b"I\x01\x02\x01\x00"),
            ("items", b"I\x01\x03\x00\x01\x02"),
            ("range", b"R\x01\x01\x00\x00\x02"),
            ("range", b"R\x01\x01\x00\x01\x01"),
            ("range", b"R\x01\x01\x00\x02\x01"),
            ("range", b"R\x01\x01\x00\x81\x00\x02"),
            ("range", b"R\x01\x01\x00\x01\x82\x00"),
            ("range", b"R\x01\x01\x00\x01\xff\xff\xff\xff\xff\x7f"),
            ("band", b"D\x01\x01\x00\x21"),
            ("band", b"D\x01\x01\x00\x00"),  # width one cannot have bucket zero
            ("band", b"D\x01\x01\x01\xff"),  # width near LIMIT/12 cannot saturate
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                match(mode, 1, [1, LIMIT], [None, None], raw)

    def test_strict_inputs_even_when_no_declines(self):
        for bad in (0, -1, True, 1.0, "1", None, LIMIT + 1):
            with self.assertRaises(ValueError):
                encode("bell", bad, [2], [2], [2])
            with self.assertRaises(ValueError):
                match("bell", bad, [2], [2], b"")
            for pos in range(3):
                vectors = [[2, 3], [2, 3], [1, 2]]
                vectors[pos][-1] = bad
                with self.assertRaises(ValueError):
                    encode("bell", 1, *vectors)
        for mode in ("other", None, [], True):
            with self.assertRaises(ValueError):
                encode(mode, 1, [1], [1], [1])
            with self.assertRaises(ValueError):
                match(mode, 1, [1], [1], b"")
        for batch in ([], [1] * 2001, {1: 1}, (1, True)):
            with self.assertRaises(ValueError):
                encode("items", 1, batch, batch, batch)
            with self.assertRaises(ValueError):
                match("items", 1, batch, batch, b"")
        for caps in ([True], [0], [1.0], ["1"], [-1], [1, 1], None):
            with self.assertRaises(ValueError):
                match("items", 1, [1], caps, b"")
        for raw in (None, bytearray(), 1, ""):
            with self.assertRaises(ValueError):
                match("bell", 1, [1], [1], raw)
        for previous, current in (([1], []), ([1, 1], [1]), ({1: 1}, [1]), ([1], {1})):
            with self.assertRaises(ValueError):
                encode("range", 1, [1], previous, current)
