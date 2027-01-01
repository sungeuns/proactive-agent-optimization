"""Verify all recorded displays, seller writes, privacy boundary and private decisions."""

import json
import unittest

from optional import catch_renew_keepsake as trial


class Trial(unittest.TestCase):
    def test_captures(self):
        doc = trial.compute()
        self.assertEqual(doc, json.loads(trial.OUT.read_bytes()))
        for run in doc["runs"]:
            self.assertEqual(run["proof"]["guest"]["requests"], 384)
            self.assertEqual(len(run["cases"]), 24)
            self.assertEqual(run["proof"]["writes"][-1]["bytes"], 1408)
            for fmt in ("html", "json"):
                for profile, targets, faces, bit in (
                    ("base", 47, 6, 47),
                    ("mixed", 20, 3, 13),
                ):
                    results = {
                        m: run["cases"][f"{profile}-{fmt}-{m}"]
                        for m in trial.design.METHODS
                    }
                    self.assertEqual(
                        results["archive"]["confirmed"], results["compact"]["confirmed"]
                    )
                    self.assertEqual(
                        results["archive"]["seen"], results["compact"]["seen"]
                    )
                    c = results["compact"]["counts"]
                    self.assertEqual(
                        (
                            c["confirmed"],
                            c["visible"],
                            c["wrong"],
                            c.get("falseDisplay", 0),
                        ),
                        (targets, faces, 0, 0),
                    )
                    self.assertEqual(results["previous"]["counts"]["confirmed"], 1)
                    self.assertEqual(results["bit"]["counts"]["confirmed"], bit)
                    self.assertEqual(results["stale"]["counts"]["held"], 63)
                    self.assertEqual(results["stale"]["counts"]["visible"], 0)

    def alter(self, change):
        data = trial.load("first")
        row = next(
            r
            for r in data["trials"]
            if r["method"] == "compact" and r["profile"] == "mixed"
        )
        change(data, row)
        with self.assertRaises(ValueError):
            trial.audit(data, False)

    def test_cannot_replace_marker(self):
        self.alter(lambda s, r: s["bench"][4]["store"].update(head="{}"))

    def test_commit_before_cart(self):
        self.alter(lambda s, r: s["bench"][2]["store"].update(end=r["finish"]))

    def test_cannot_omit_summary(self):
        self.alter(lambda s, r: r["response"].update(packet="{}"))

    def test_hold_and_eligibility(self):
        self.alter(lambda s, r: r["result"]["picked"].append("OW-G"))

    def test_reject_false_approval(self):
        self.alter(lambda s, r: r["accepted"][0].update(witness=6))

    def test_do_not_double_send(self):
        self.alter(lambda s, r: r.update(duplicate=r["accepted"]))

    def test_missing_samples(self):
        self.alter(lambda s, r: r["frames"].pop())

    def test_no_shortcut_to_cart_truth(self):
        self.alter(lambda s, r: s["bench"][2]["cart"][2]["result"].update(status=201))
