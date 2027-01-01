"""A display counts only when actual observed pixels agree with the private queue."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_board_screen as study


class BoardScreen(unittest.TestCase):
    def test_complete_evidence(self):
        report = study.grade(study.read())
        self.assertEqual(
            (report["matched_carts"], report["diagnostic_carts"]), (98, 16)
        )
        self.assertEqual(report["arms"]["current_html"]["single"], 1)
        for key in ("board", "events", "event_html"):
            row = report["arms"][key]
            self.assertEqual((row["single"], row["silent"]), (5, 21))
            self.assertEqual(
                sum(
                    row[k] for k in ("late", "unknown", "wrong", "duplicates", "short")
                ),
                0,
            )
        self.assertEqual(report["arms"]["board"]["duplicates_checked"], 13)
        self.assertEqual(report["arms"]["board"]["acks"], 4)
        self.assertEqual(report["diagnostics"]["board"]["single"], 2)
        self.assertGreater(
            report["arms"]["board"]["body"], report["arms"]["events"]["body"]
        )

    def test_receipt_cannot_substitute_for_a_visible_card(self):
        doc = study.read()
        for frame in doc["cases"][3]["screens"]["full"]["samples"]:
            frame[1] = "blank"
        row = study.grade(doc)["cases"]["restart"]["board"]
        self.assertEqual((row["acks"], row["single"], row["missed"]), (1, 0, 1))

    def test_shortened_appearance_is_a_miss_even_after_successful_ack(self):
        doc = study.read()
        frames = doc["cases"][3]["screens"]["full"]["samples"]
        start = next(t for t, label, _ in frames if label != "blank")
        for frame in frames:
            if frame[0] >= start + 400:
                frame[1] = "blank"
        row = study.grade(doc)["cases"]["restart"]["board"]
        self.assertEqual(
            (row["acks"], row["short"], row["single"], row["missed"]), (1, 1, 0, 1)
        )

    def test_exact_expiry_and_first_late_frame_both_fail(self):
        row = study.read()["cases"][3]
        panel = row["screens"]["full"]
        samples = panel["samples"]
        sku = study.live.SKUS[0]
        scoring = study.live.s
        totals = {key: value[1]["total"] for key, value in row["carts"].items()}
        end = row["final"][1]["until"]
        last = max(i for i, frame in enumerate(samples) if frame[1] != "blank")
        cleared = samples[last + 1][2]
        for delta in (-1, 0, 1):
            shift = end - cleared + delta
            shifted = [[t + shift, label, s + shift] for t, label, s in samples]
            spans, _, unknown = scoring.periods(
                shifted, panel["first"][0] + shift, panel["retry"][0] + shift, totals
            )
            score = scoring.score(spans[sku], end, True, True, unknown)
            self.assertEqual(
                (score["single"], score["late"]), (int(delta < 0), int(delta >= 0))
            )

    def test_wire_queue_and_after_ack_must_match(self):
        doc = study.read()
        for keys, bad in (
            (("sync", "full", "sha256"), "f" * 64),
            (("sync", "full", "review", "new"), []),
            (("sync", "full", "duplicate", "receipt"), False),
            (("finish", "full", 1, "replay", "status"), "updated"),
        ):
            copy = deepcopy(doc)
            data = copy["cases"][3]
            for key in keys[:-1]:
                data = data[key]
            data[keys[-1]] = bad
            with self.assertRaises(ValueError):
                study.grade(copy)
