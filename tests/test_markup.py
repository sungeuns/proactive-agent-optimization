"""Independent page, clock and receipt checks for the paired markup experiment."""

import json
import re
import subprocess
import sys
import unittest
from itertools import product

from experiments import markup as lab


class MarkupTests(unittest.TestCase):
    def test_only_script_differs(self):
        script = re.compile(r'<script type="application/ld\+json">(.*?)</script>')
        for case, layout, at in product(lab.CHECKOUT, lab.LAYOUTS, range(0, 3600, 100)):
            visible, structured = lab.publication(case, at, lab.catalog(case, at))
            first, second = lab.pages(layout, visible, structured)
            self.assertEqual(script.subn("", second), (first, 1))
            self.assertNotIn("<script", first)
            self.assertEqual(lab.Reader(first).read("blind"), lab.Reader(second).read("blind"))
        plain, marked = lab.pages("stable", lab.Offer(), lab.Offer())
        self.assertIn("상품가 ₩680,000 / 배송비 ₩20,000", plain)
        self.assertIn("₩700,000", plain)
        offer = json.loads(script.search(marked)[1])["offers"]
        self.assertEqual(offer["price"], "680000")
        self.assertEqual(offer["shippingDetails"]["shippingRate"]["value"], "20000")

    def test_readers_and_equal_clocks(self):
        for reader, expected in (("selector", 12), ("label", 24), ("both_labels", 36)):
            rows = [
                lab.watch("normal", layout, phase, reader)
                for layout, phase in product(lab.LAYOUTS, lab.PHASES)
            ]
            for row in rows:
                checks = row["checks"]
                phase = int(row["id"].split(".")[-1])
                self.assertEqual([c["at"] for c in checks], [phase, phase + 1200, phase + 2400])
            report = lab.replay(rows, 15)
            self.assertEqual(report["readsPerArm"], 108)
            self.assertEqual(report["before"]["hit"], expected)
            self.assertEqual(report["after"]["hit"], 36)
            self.assertEqual(report["gained"], 36 - expected)
            self.assertEqual(report["lost"] + report["invalidCreated"], 0)

    def test_visible_fallback_preserves_unknown_cost_and_rejects_stale_fee(self):
        for case, expected in (("undisclosed", None), ("stale_fee", 710000)):
            row = lab.watch(case, "class", 600, "visible_first")
            self.assertEqual(row["checks"][0]["after"]["total"], expected)
        row = lab.watch("normal", "relabel", 600, "visible_first")
        self.assertEqual(row["checks"][0]["before"], "unreadable")
        self.assertEqual(row["checks"][0]["after"]["total"], 700000)

    def test_exported_panel_including_stolen_second_opening(self):
        exported = subprocess.check_output(
            [sys.executable, "-B", "-m", "experiments.markup", "--sample"], cwd=lab.ROOT
        )
        rows = json.loads(exported)
        self.assertEqual(rows, lab.sample())
        report = lab.replay(rows, 15)
        self.assertEqual(report["gained"], 1)
        self.assertEqual(report["lost"], 2)
        self.assertEqual(report["invalidCreated"], 2)
        self.assertEqual(report["unknown"], 1)
        stolen, rollback, flash, revoked = report["details"][4:8]
        self.assertEqual(stolen["before"]["delay"], 2215 - 600)
        self.assertEqual(stolen["after"]["reason"], "mismatch")
        self.assertEqual(stolen["after"]["check"], 1)
        self.assertEqual(rollback["after"]["reason"], "changed")
        self.assertEqual(flash["after"]["outcome"], "miss")
        self.assertEqual(revoked["after"]["reason"], "permission")

    def test_repair_uses_current_quote_and_respects_surprise_change(self):
        rows = [
            lab.watch(case, "stable", phase, "label", "catalog")
            for case, phase in (("stale_reopen", 1000), ("both_stale", 600), ("rollback", 900))
        ]
        details = lab.replay(rows, 15)["details"]
        self.assertEqual(
            [(d["before"]["outcome"], d["after"]["outcome"]) for d in details],
            [("invalid", "hit"), ("invalid", "quiet"), ("invalid", "invalid")],
        )
        self.assertEqual(lab.replay(rows, 14)["details"][2]["after"]["outcome"], "hit")

    def test_saved_panel_counts(self):
        # verify.py separately regenerates the full matrix byte for byte.
        runs = json.loads(lab.REPORT.read_bytes())["runs"]
        for reader, comparisons in runs.items():
            for clock, report in comparisons.items():
                with self.subTest(reader=reader, clock=clock):
                    self.assertEqual(report["rows"], 20 * 3 * 12)
                    self.assertEqual(report["eligible"], 9 * 36)
                    self.assertEqual(report["negative"], 7 * 36)
                    self.assertEqual(report["controls"], 2 * 36)
                    self.assertEqual(report["unknown"], 2 * 36)
                    before, after = report["before"], report["after"]
                    self.assertEqual(
                        after["hit"] - before["hit"], report["gained"] - report["lost"]
                    )
                    self.assertEqual(
                        after["invalid"] - before["invalid"],
                        report["invalidCreated"] - report["invalidFixed"],
                    )
                    if reader == "blind":
                        self.assertEqual(before, after)
                        self.assertEqual(report["gained"] + report["lost"], 0)
                    if reader in lab.REPAIRS:
                        self.assertEqual(before, runs["label"][clock]["after"])
        repair = runs["catalog"]
        self.assertEqual(repair["15"]["after"]["hit"], 153)
        self.assertEqual(repair["15"]["after"]["invalid"], 9)
        self.assertEqual(repair["15_shifted_50"]["after"]["invalid"], 0)


if __name__ == "__main__":
    unittest.main()
