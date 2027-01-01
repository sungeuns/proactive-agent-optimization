"""Disconnected consumers validate snapshots and compare independently derived decisions."""

import json
import unittest
from unittest.mock import patch

from optional import catch_renew_roster_history_rejoin as h


class Reconnect(unittest.TestCase):
    def check_all(self, rows, p, q):
        flags = [h.flags(f, rows[0], 100) for f in rows]
        responses = h.payloads(rows, flags, p, q)
        for arm, payload in responses.items():
            h.validate(arm, payload, rows, flags, p, q, True)
        h.compare(responses, rows, p, q)
        return responses

    def test_missing_inside_is_not_a_display(self):
        # Return during absence, lack of evidence and exceeding a private cap.
        rows = [
            [100] * 5,
            [100, 101, 100, 130, 100],
            [111, None, None, 100, 120],
            [100, 108, None, None, 120],
            [100, 100, 100, 100, 100],
        ]
        replies = self.check_all(rows, 1, 4)
        for arm in h.ARMS:
            self.assertEqual(
                h.recover(arm, replies[arm], rows[:2], 4),
                {1, 3} if arm == "latest" else {0, 1, 3, 4},
            )
            if arm != "bits":
                self.assertEqual(
                    h.recover(arm, replies[arm], rows[:2], 4, 110),
                    {3} if arm == "latest" else {0, 3, 4},
                )
        with self.assertRaises(ValueError):
            h.recover("bits", replies["bits"], rows[:2], 4, 110)

    def test_already_served_and_missing_current(self):
        rows = [[450] * 3, [500] * 3, [450, 480, None], [510] * 3, [450, None, 450]]
        replies = self.check_all(rows, 2, 4)
        for arm, payload in replies.items():
            self.assertEqual(h.recover(arm, payload, rows[:3], 4), {2})

    def test_incorrect_witness_cannot_pass(self):
        prices = [[100], [180], [101], [80]]
        base = [h.flags(f, prices[0], 100) for f in prices]
        for arm, value in (("peaks", [[0, 101]]), ("bits", "00")):
            wrong = h.event(3, [h.patch(prices[0], prices[-1]), value])
            with self.assertRaises(ValueError):
                h.validate(arm, wrong, prices, base, 0, 3, True)
        with self.assertRaises(ValueError):
            h.unpack("ff", 7)

    def test_empty_and_out_of_order_patches(self):
        same = [350] * 12
        self.assertEqual(h.patch(same, same), ["d", []])
        self.assertEqual(h.patch(same, [None] * 12)[0], "f")
        for bad in [
            ["f", []],
            ["d", [[1, 0], [1, 0]]],
            ["d", [[2, 0], [1, 0]]],
            ["d", [[12, 0]]],
        ]:
            with self.assertRaises(ValueError):
                h.apply(same, bad)

    def test_nonadjacent_digit_proxy(self):
        source = [359, 377, 301, 359, 377, None, 301, 359, 1234, 356, 355]
        prices = [[v] * 192 for v in source]
        code = h.r.evidence(prices)
        ref = h.references(prices)
        proxy, _ = h.restore(code, ref)
        for p, q in h.positions():
            self.assertEqual(
                len(h.r.packet(h.patch(proxy[p], proxy[q]))),
                len(h.r.packet(h.patch(prices[p], prices[q]))),
            )
        ref[0] = "a" * 192
        with self.assertRaises(ValueError):
            h.restore(code, ref)

    def test_generated_small_tapes(self):
        # Each item follows a different deterministic phase, including cents and holes.
        options = (None, 90, 100, 101, 109, 110, 111, 240)
        tape = [[100] * 13] + [
            [options[(t * t + 3 * i + t * i) % 8] for i in range(13)] for t in range(10)
        ]
        for p, q in h.positions():
            self.check_all(tape, p, q)


class Recount(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(h.r, "Local", side_effect=AssertionError),
            patch.object(h.r, "study_data", side_effect=AssertionError),
        ):
            cls.study = h.verified()

    def test_alternate_definition(self):
        # Find the first above-cap mark per product, then scan the suffix for returns.
        source = json.loads(h.r.OUT.read_bytes())
        for key in ("late", "early"):
            witnessed = set()
            recoverable = set()
            extra_with_gap = 0
            for row in self.study[key]["rows"]:
                p, q = row["p"], row["q"]
                need = known = 0
                for g, group in enumerate(source[key]["symbols"]):
                    for i, track in enumerate(zip(*group, strict=True)):

                        def high(ch):
                            return ch != "-" and h.r.CODES.index(ch) % 4 >= 2

                        if track[q] == "-" or high(track[q]):
                            continue
                        first = next(
                            (t for t, c in enumerate(track[:q]) if high(c)), None
                        )
                        if first is None or any(
                            c != "-" and not high(c) for c in track[first : p + 1]
                        ):
                            continue
                        need += 1
                        known += int(first <= p)
                        witnessed.add((g, i))
                        if first > p:
                            recoverable.add((g, i))
                            extra_with_gap += int("-" in track[:q])
                self.assertEqual(need, row["100"]["confirmed"])
                self.assertEqual(known, row["100"]["latest"])
            self.assertEqual(witnessed, recoverable)
            self.assertEqual(
                (len(witnessed), extra_with_gap),
                (209, 96) if key == "late" else (170, 59),
            )

    def test_predeclared_positions_and_costs(self):
        rows = self.study["late"]["rows"]
        self.assertEqual(len(rows), 24)
        self.assertEqual(
            [h.summary(rows, size)["windows"] for size in h.SIZES], [9, 7, 5, 3]
        )
        summary = h.summary(rows)
        self.assertEqual(summary["100"]["confirmed"], 1766)
        self.assertEqual(summary["100"]["latest"], 945)
        self.assertEqual(summary["100"]["unsafe"], 0)
        self.assertEqual(summary["110"]["unsafe"], 243)
        self.assertEqual(
            [sum(summary["interest"][k]) for k in h.ARMS],
            [1026260, 1213295, 1188589, 1053908, 1103603],
        )
        self.assertEqual(sum(summary["public"]["bits"]), 190251)
