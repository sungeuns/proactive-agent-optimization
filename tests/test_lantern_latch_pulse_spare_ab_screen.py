"""Independent checks on blinded content comparisons and real screen scores."""

import unittest

from optional import lantern_latch_pulse_spare_ab_screen as screen

run = screen.run


class ContentTest(unittest.TestCase):
    def test_literal_html_and_integer_payloads_are_strict(self):
        before = dict(zip(run.SKUS, run.H, strict=True))
        now = dict(zip(run.SKUS, run.AB, strict=True))
        for name in screen.ARMS:
            raw = run.encode(name, 2, before, now)
            want = before if name.startswith("pair") else None
            self.assertEqual(run.decode(name, 2, raw), (want, now))
            for bad in (raw + b"x", raw[:-1], b"?" + raw[1:]):
                with self.assertRaises(ValueError):
                    run.decode(name, 2, bad)
            if name.endswith("html"):
                self.assertIn(b"99,000", raw)
                self.assertEqual(b"102,000" in raw, want is not None)

    def test_equal_format_pairs_and_different_recovered_items(self):
        result = screen.grade(screen.read())
        self.assertEqual(
            (result["states"], result["carts"], result["calls"]), (40, 48, 28)
        )
        for name, row in result["arms"].items():
            self.assertEqual(
                (row["eligible"], row["reachable"], row["original_deadline"]),
                (14, 12, 9),
            )
            self.assertEqual(row["correct_start"], 9 if name.startswith("pair") else 6)
            self.assertEqual(row["controls"], row["silent"])
            for k in ("wrong", "duplicates", "unknown", "late", "unwanted"):
                self.assertEqual(row[k], 0)
        for key, matched in result["paired"].items():
            a, b = key.split("__")
            count = 0 if a[:4] == b[:4] else 3
            self.assertEqual(
                (matched["first_only"], matched["second_only"]), (count, count)
            )
        for case, a, b in (("same_total", 0, 2), ("extra_drop", 1, 0), ("mixed", 2, 1)):
            rows = result["cases"][case]
            self.assertEqual(
                (
                    rows["current_html"]["original_deadline"],
                    rows["pair_int"]["original_deadline"],
                ),
                (a, b),
            )

    def test_mismatched_receipt_schedule_is_rejected(self):
        doc = screen.read()
        doc["cases"][3]["steps"][1]["sync"]["pair_int"] = {}
        with self.assertRaises(ValueError):
            screen.grade(doc)
