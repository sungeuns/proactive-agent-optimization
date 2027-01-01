"""Independent byte vectors and reconciliation of item and batch histories."""

import unittest
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_batch as b
from optional import lantern_latch_pulse_gap_hint as prior

MODES = ("nibble", "exact", "sparse")
MAXIMUM = 999999999999


def uleb(n):
    """Build a little-endian base-128 vector by its minimum digit count."""
    width = max(1, (n.bit_length() + 6) // 7)
    return bytes(
        ((n >> (7 * j)) & 127) | (128 if j + 1 < width else 0) for j in range(width)
    )


class GapBatchTest(unittest.TestCase):
    def check_wire(self, kind, amounts, raw):
        before = amounts.copy()
        encoded = b.encode(kind, amounts)
        self.assertEqual(amounts, before)
        self.assertIs(type(encoded), bytes)
        self.assertEqual(encoded, raw)
        expected = [min(v, 15) for v in amounts] if kind == "nibble" else amounts
        got = b.decode(kind, raw, len(amounts))
        self.assertIs(type(got), list)
        self.assertTrue(all(type(v) is int for v in got))
        self.assertEqual(got, expected)

    def test_low_nibble_first_and_saturation(self):
        for low, high in product(range(16), repeat=2):
            self.check_wire("nibble", [low, high], bytes([low + 16 * high]))
        self.check_wire("nibble", [0, 14, 15, 16, MAXIMUM], bytes.fromhex("e0 ff 0f"))
        # Half a byte in the last position is never a second price.
        for pad in range(1, 16):
            with self.assertRaises(ValueError):
                b.decode("nibble", bytes([0x21, pad * 16 + 3]), 3)

    def test_lsb_bitmap_and_canonical_positive_values_in_catalog_order(self):
        prices = [1, 127, 128, 255, 16383, 16384, 2**35 - 1, MAXIMUM]
        for mask in range(256):
            values = [v if mask & (1 << i) else 0 for i, v in enumerate(prices)]
            self.check_wire(
                "sparse", values, bytes([mask]) + b"".join(uleb(v) for v in values if v)
            )
            self.check_wire("exact", values, b"".join(map(uleb, values)))
        values = [1, 0, 0, 0, 0, 0, 0, 128, 0, 300]
        self.check_wire("sparse", values, bytes.fromhex("81 02 01 80 01 ac 02"))
        self.check_wire("exact", [0, 127, 128, 300], bytes.fromhex("00 7f 80 01 ac 02"))
        for count in range(1, 16):
            if count % 8:
                raw = (1 << count).to_bytes((count + 7) // 8, "little")
                with self.assertRaises(ValueError):
                    b.decode("sparse", raw, count)

    def test_capacity_bound_and_all_varint_boundaries(self):
        for mode in MODES:
            self.check_wire(mode, [], b"")
        values = [0, MAXIMUM] + [v for k in range(7, 36, 7) for v in (2**k - 1, 2**k)]
        self.check_wire("exact", values, b"".join(map(uleb, values)))
        for v in (0, MAXIMUM):
            values = [v] * 2000
            self.check_wire("nibble", values, (b"\xff" if v else b"\0") * 1000)
            self.check_wire("exact", values, uleb(v) * 2000)
            self.check_wire(
                "sparse", values, b"\xff" * 250 + uleb(v) * 2000 if v else b"\0" * 250
            )

    def test_strict_framing_no_silent_truncation(self):
        for mode in MODES:
            values = [0, 1, 128, 0, MAXIMUM]
            valid = b.encode(mode, values)
            for i in range(len(valid)):
                with self.assertRaises(ValueError):
                    b.decode(mode, valid[:i], len(values))
            for extra in (b"\0", b"\x01", b"\xff"):
                with self.assertRaises(ValueError):
                    b.decode(mode, valid + extra, len(values))
                with self.assertRaises(ValueError):
                    b.decode(mode, extra, 0)
        for bad in (
            b"\x80\0",
            b"\x81\0",
            b"\x80\x81\0",
            b"\x80" * 6 + b"\x01",
            uleb(MAXIMUM + 1),
        ):
            for mode, prefix in (("exact", b""), ("sparse", b"\x01")):
                with self.assertRaises(ValueError):
                    b.decode(mode, prefix + bad, 1)
        with self.assertRaises(ValueError):
            b.decode("sparse", b"\x01\0", 1)

    def test_invalid_values_counts_and_unknown_modes(self):
        for mode in MODES:
            for invalid in (-1, True, False, 1.0, None, "1", MAXIMUM + 1):
                with self.assertRaises(ValueError):
                    b.encode(mode, [invalid])
            with self.assertRaises(ValueError):
                b.encode(mode, [0] * 2001)
            for count in (-1, False, True, 1.0, 2001):
                with self.assertRaises(ValueError):
                    b.decode(mode, b"\0", count)
            with self.assertRaises(ValueError):
                b.decode(mode, bytearray([0]), 1)
        for kind in ("none", "invalid"):
            with self.assertRaises(ValueError):
                b.encode(kind, [1])
            with self.assertRaises(ValueError):
                b.decode(kind, b"\x01", 1)

    def test_one_probe_covers_all_prices_with_middle_quotes(self):
        direct = ((103, 99, 0, 100), 0, True)
        row = b.blank()
        b.compare(row, [direct])
        self.assertEqual(row, b.blank() | {"groups": 1, "found": 1})
        # Two uncertain nibbles on either side of the cap. The same response
        # includes the two-byte excess of an already ineligible item.
        b.compare(
            row,
            [
                direct,
                ((50, 50, 2, 100), 50, False),
                ((50, 50, 1, 100), 51, True),
                ((102, 103, 1, 100), 128, False),
                ((49, 49, 1, 100), 0, False),
            ],
        )
        self.assertEqual((row["groups"], row["found"]), (2, 3))
        for kind, body, requests in (
            ("none", 5, 1),
            ("nibble", 7, 1),
            ("exact", 5, 0),
            ("sparse", 5, 0),
        ):
            self.assertEqual(
                row["arms"][kind],
                {"body": body, "requests": requests, "with64": body + 64 * requests},
            )

    def test_pinned_totals_include_partial_groups_and_match_individual_study(self):
        doc = b.read()
        reference = prior.read()
        for years in (("2023", "2024"), ("2025",)):
            individual = prior.totals(reference, offset=20, years=years)
            solo = individual["arms"]
            for width in (1, 10, 100):
                row = b.totals(doc, width, years=years)
                if len(years) == 2:
                    self.assertEqual(row, b.totals(doc, width))
                groups = sum(
                    (reference["panels"][year]["support"]["selected"] + width - 1)
                    // width
                    for year in years
                )
                self.assertEqual(row["groups"], groups * 24)
                self.assertEqual(row["found"], individual["found"])
                arms = row["arms"]
                self.assertEqual(set(arms), {"none", *MODES})
                self.assertEqual(arms["exact"]["body"] * 8, solo["exact"]["bits"])
                for key, arm in arms.items():
                    requests = arm["requests"]
                    single = solo[key]["probes"]
                    self.assertLessEqual(requests, min(single, groups * 24))
                    self.assertGreaterEqual(requests * width, single)
                    self.assertEqual(arm["with64"], arm["body"] + requests * 64)
                self.assertLessEqual(
                    arms["nibble"]["requests"], arms["none"]["requests"]
                )
                # Sparse masks send at least one bit per interior observation,
                # plus exact ULEB128 for positive excesses. At width 1 they
                # need an entire byte per mask, even when the excess is zero.
                sent = individual["sent"]
                packed = solo["sparse"]["bits"]
                self.assertGreaterEqual(arms["sparse"]["body"] * 8, packed)
                upper = sent + (packed - sent) // 8
                self.assertLessEqual(arms["sparse"]["body"], upper)
                if width == 1:
                    self.assertEqual(arms["sparse"]["body"], upper)
                    self.assertGreater(arms["sparse"]["body"], arms["exact"]["body"])
                else:
                    self.assertLess(arms["sparse"]["body"], arms["exact"]["body"])

    def test_fewer_requests_do_not_guarantee_smaller_bodies(self):
        doc = b.read()
        for years, requests, total in (
            (("2023", "2024"), (1199, 934), (101677, 120480)),
            (("2025",), (745, 327), (63678, 54067)),
        ):
            arms = b.totals(doc, 100, years=years)["arms"]
            for kind, count, cost in zip(
                ("none", "nibble"), requests, total, strict=True
            ):
                self.assertEqual(arms[kind]["requests"], count)
                self.assertEqual(arms[kind]["with64"], cost)
            self.assertGreater(arms["nibble"]["body"], arms["none"]["body"])

    def test_modified_result_rejected_before_use(self):
        original = b.FILE.read_bytes()
        with patch.object(b, "FILE") as file:
            file.read_bytes.return_value = original + b" "
            with self.assertRaises(ValueError):
                b.read()
