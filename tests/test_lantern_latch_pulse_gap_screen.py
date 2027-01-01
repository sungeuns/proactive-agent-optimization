"""Audit the witnessed-gap trial using only the pinned observations."""

import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_screen as screen

run = screen.run
A, B = run.SKUS


class WitnessTrialTest(unittest.TestCase):
    def test_authoritative_sale_windows_and_optional_proof(self):
        prices = {A: 99000, B: 98000}
        witness = {A: (1450, 124000), B: (1451, 100000)}
        for arm in run.ARMS:
            raw = run.encode(arm, 2050, 7000, 2000, prices, witness)
            expected = witness if arm.startswith("proof") else {}
            begin = None if arm == "current_html" else 2000
            self.assertEqual(
                run.decode(arm, raw), (2050, 7000, begin, prices, expected)
            )
            if arm == "proof_html":
                self.assertIn("장바구니", raw.decode())
                self.assertIn(b"124,000", raw)
            if arm == "proof_int":
                self.assertEqual(len(raw), 56)
            for malformed in (raw[:-1], raw + b" ", bytes(16) + raw[16:]):
                with self.assertRaises(ValueError):
                    run.decode(arm, malformed)
        for invalid in ({A: (1450, 124000)}, {A: (2000, 124000), B: (1451, 100000)}):
            with self.assertRaises(ValueError):
                run.encode("proof_int", 2050, 7000, 2000, prices, invalid)

    def test_private_previous_deadline_and_rejected_witness(self):
        prices = {A: 99000, B: 98000}
        for arm in ("proof_html", "proof_int"):
            with (
                TemporaryDirectory() as folder,
                patch.object(run.old, "now", return_value=1050) as now,
            ):
                db = Path(folder) / "watch.db"
                run.receive(arm, db, 1, run.encode(arm, 1020, 2000, 1000, prices, {}))
                now.return_value = 3100
                for u in (1999, 2000, 2001):
                    witness = {A: (u, 124000), B: (2050, 100000)}
                    raw = run.encode(arm, 3050, 8000, 3000, prices, witness)
                    if u <= 2000:
                        with self.assertRaises(ValueError):
                            run.receive(arm, db, 2, raw)
                    else:
                        reply = run.receive(arm, db, 2, raw)["reply"]
                        self.assertEqual(list(reply["pending"]), [A])
                        self.assertFalse(reply["may_display"])

    def test_guest_cart_is_for_one_unit_same_sku_inside_gap(self):
        row = screen.read()["cases"][3]
        end, begin = row["initial"][1]["until"], row["final"][1]["begin"]
        self.assertEqual(run.proof(row["middle"], end, begin)[A][1], 124000)
        for key, bad in (
            ("quantity", True),
            ("sku", B),
            ("currency", "USD"),
            ("stock", False),
            ("fee", 0),
            ("total", 124001),
            ("at", end),
            ("end", begin),
        ):
            carts = deepcopy(row["middle"])
            carts[A][1][key] = bad
            with self.assertRaises(ValueError):
                run.proof(carts, end, begin)

    def test_verified_trials(self):
        doc = screen.read()
        report = screen.grade(doc)
        self.assertEqual(
            (report["initial_carts"], report["middle_carts"], report["final_carts"]),
            (24, 18, 24),
        )
        self.assertEqual(report["middle_parallel_ms"], 2988)
        self.assertLessEqual(report["max_gap_ms"], 100)
        self.assertGreaterEqual(min(report["visible_ms"]), 420)
        for name, hits, wrong, body in (
            ("current_html", 1, 0, 4484),
            ("window_html", 5, 3, 5781),
            ("proof_html", 5, 0, 6268),
            ("proof_int", 5, 0, 982),
        ):
            r = report["arms"][name]
            self.assertEqual(
                (r["eligible"], r["single"], r["missed"]), (5, hits, 5 - hits)
            )
            self.assertEqual(
                (r["controls"], r["unwanted"], r["silent"]), (19, wrong, 19 - wrong)
            )
            self.assertEqual(r["body"], body)
            for key in (
                "unknown",
                "wrong",
                "duplicates",
                "short",
                "late",
                "unrequested",
            ):
                self.assertEqual(r[key], 0)
        cases = report["cases"]
        self.assertEqual(
            [k for k, v in cases.items() if v["window_html"]["unwanted"]],
            ["untouched", "at_cap", "mixed"],
        )
        untouched = doc["cases"][5]
        quote = untouched["middle"][A][1]
        self.assertEqual(quote["total"], 99000)
        self.assertTrue(0 < quote["end"] - untouched["initial"][1]["until"] < 1000)
        for fault in ("stock", "withdraw", "expired", "denied"):
            self.assertTrue(all(r["silent"] == 2 for r in cases[fault].values()))

    def test_independent_reconciliation_and_pixel_evidence(self):
        doc = screen.read()
        for key, path, bad in (
            ("initial", [1, "begin"], 0),
            ("middle", [A, 1, "sku"], B),
            ("middle", [A, 1, "total"], 99000),
            ("sync", ["proof_int", "sha256"], "0" * 64),
            ("screens", ["proof_int", "retry", 1, "status"], "accepted"),
        ):
            changed = deepcopy(doc)
            target = changed["cases"][3][key]
            for field in path[:-1]:
                target = target[field]
            target[path[-1]] = bad
            with self.assertRaises(ValueError):
                screen.grade(changed)
        for sample in doc["cases"][3]["screens"]["proof_int"]["samples"]:
            sample[1] = "blank"
        self.assertEqual(screen.grade(doc)["arms"]["proof_int"]["single"], 4)
