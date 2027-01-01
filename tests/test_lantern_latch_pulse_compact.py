"""Test encoding reversibility, adverse input shape and recorded HTTP accounting."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_compact as compact

lab = compact.lab


class CompactHTTP(unittest.TestCase):
    def test_preserve_price_bands_without_fixed_low_digits(self):
        old_prev, new_prev = {}, {}
        fixed, variable = set(), set()
        for day in range(1, 13):
            current = lab.prices(1000, True, day)
            varied = compact.irregular(1000, True, day)
            if day == 1:
                self.assertEqual(current, varied)
            for key, value in current.items():
                self.assertEqual(value // 1000, varied[key] // 1000)
                self.assertEqual(value <= lab.CAP, varied[key] <= lab.CAP)
                if day > 1:
                    delta = value - old_prev[key]
                    other = varied[key] - new_prev[key]
                    self.assertEqual(bool(delta), bool(other))
                    fixed.add(delta)
                    variable.add(other)
            old_prev, new_prev = current, varied
        self.assertGreater(len(variable), 100 * len(fixed))

    def test_ordinary_and_compact_inputs_match_at_every_successful_visit(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = lab.fixtures(Path(tmp), 100, True)
            packed, choice = compact.compact(rows)
            self.assertEqual(packed[0], rows[0])
            self.assertGreater(choice["daily"]["dense"], 0)
            for name in lab.OFFLINE:
                previous = {}
                for seq, (old, new) in enumerate(zip(rows, packed, strict=True), 1):
                    self.assertEqual(old[:2], new[:2])
                    if name not in old[2]:
                        self.assertNotIn(name, new[2])
                        continue
                    doc = new[2][name]
                    if seq > 1 and doc["v"] == 2:
                        self.assertEqual(
                            compact.wire.expand(doc, previous), old[2][name]
                        )
                    else:
                        self.assertEqual(doc, old[2][name])
                    previous = old[0]

    def test_compact_schedule_preserves_raw_prices_in_partial_cases(self):
        def offline(pair, doc, mode, path, day, cache, counts):
            return lab.decode(lab.render(doc, mode), mode)

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(lab, "request", offline),
        ):
            root = Path(tmp)
            cases = list(compact.experiment(root, None, 100, False, False))
            daily, gap = [case["arms"] for case in cases]
            self.assertEqual(daily[compact.COMPACT]["scores"]["exact"], 3)
            self.assertEqual(gap[compact.COMPACT]["scores"]["exact"], 2)
            self.assertEqual(gap["current_json"]["scores"]["exact"], 1)
            self.assertEqual(
                gap["pulse_json"]["scores"], gap[compact.COMPACT]["scores"]
            )

    def test_sum_headers_bodies_and_counts(self):
        cases = compact.read()["cases"]
        self.assertEqual(len(cases), 18)
        self.assertEqual(
            sum(a["total"]["requests"] for c in cases for a in c["arms"].values()), 540
        )
        for key in compact.KINDS:
            self.assertGreater(sum(case["choices"][key] for case in cases), 0)
        for case in cases:
            arms = case["arms"]
            self.assertEqual(arms["pulse_json"]["init"], arms[compact.COMPACT]["init"])
            self.assertEqual(
                arms["pulse_json"]["scores"], arms[compact.COMPACT]["scores"]
            )

    def test_tampered_metadata_price_score_or_byte_counts(self):
        doc = compact.read()
        for key in ("irregular", "choices", "scores", "bytes"):
            row = doc["cases"][-1]
            data = row["arms"][compact.COMPACT]
            if key == "irregular":
                row[key] = False
            elif key == "choices":
                row[key]["sparse"] += 1
            elif key == "scores":
                data[key]["missed"] += 1
            else:
                data["updates"]["response_headers"] += 1
            with self.assertRaises(ValueError):
                compact.validate(doc)
            doc = compact.read()
