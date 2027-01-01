"""Check the six-price lab against the actual receipts, pixels and control arms."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from unittest.mock import patch

from optional import catch_renew_resume as study


class ResumeTrials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shop = study.load("first")
        cls.report = study.compute()

    def sample(self, method="continuous", joined=1):
        return next(
            i
            for i, r in enumerate(self.shop["trials"])
            if (r["join"], r["format"], r["method"]) == (joined, "html", method)
        )

    def reject(self, change):
        s = deepcopy(self.shop)
        change(s, s["trials"][self.sample()])
        with self.assertRaises(ValueError):
            study.audit(s, False)

    def test_saved_report(self):
        self.assertEqual(self.report, json.loads(study.OUT.read_bytes()))
        for run in self.report["runs"]:
            self.assertEqual(len(run["cases"]), 24)
            self.assertEqual(run["proof"]["guest"]["requests"], 384)
            self.assertEqual(run["proof"]["public"]["items"], 384)

    def test_known_outcomes(self):
        totals = self.report["results"]
        expected = {
            "now": (192, 28, 312, 28),
            "baseline": (0, 0, 0, 0),
            "previous": (8, 8, 0, 0),
            "skip": (192, 28, 4, 4),
            "history": (192, 28, 0, 0),
            "continuous": (192, 28, 0, 0),
        }
        self.assertEqual(set(totals), set(expected))
        for method, counts in totals.items():
            c = Counter(counts)
            self.assertEqual(
                (c["targets"], c["faceTargets"], c["items"], c["requests"]),
                (192, 28, 512, 8),
            )
            self.assertEqual(
                (c["confirmed"], c["visible"], c["wrong"], c["falseDisplay"]),
                expected[method],
            )
            self.assertEqual(c["lateFrames"], 0)

    def test_both_formats_and_enrollment_times(self):
        for run in self.report["runs"]:
            for fmt in ("html", "json"):
                for joined, n in ((1, 47), (4, 1)):
                    prefix = f"{joined}-{fmt}-"
                    result = run["cases"][prefix + "continuous"]
                    full = run["cases"][prefix + "history"]
                    self.assertEqual(result["confirmed"], full["confirmed"])
                    self.assertEqual(result["seen"], full["seen"])
                    self.assertEqual(len(result["confirmed"]), n)
                    self.assertIn("OW-F", result["seen"])
                    self.assertTrue({"OW-C", "OW-G"}.isdisjoint(result["confirmed"]))

    def test_provenance(self):
        r = self.shop["trials"][self.sample()]
        self.assertEqual(r["selected"]["OW-A"], 2)
        self.assertEqual(r["selected"]["OW-F"], 5)
        self.assertEqual(
            self.shop["trials"][self.sample(joined=4)]["selected"], {"OW-F": 5}
        )
        self.assertEqual(
            self.shop["trials"][self.sample("skip")]["selected"]["OW-C"], 2
        )
        self.reject(lambda s, r: r["selected"].update({"OW-A": 5}))
        self.reject(lambda s, r: r["selected"].update({"OW-F": 2}))
        self.reject(lambda s, r: r["selected"].update({"OW-C": 2}))

    def test_revocation(self):
        for row in self.shop["trials"]:
            self.assertTrue(
                all("OW-G" not in row[k] for k in ("selected", "issued", "decisions"))
            )
        self.reject(lambda s, r: r["selected"].update({"OW-G": 2}))
        self.reject(lambda s, r: r["issued"].update({"OW-G": r["issued"]["OW-F"]}))

    def test_invalid_cart_and_tariff(self):
        self.reject(lambda s, r: s["bench"][2]["cart"][2]["result"].update(status=201))
        self.reject(
            lambda s, r: s["bench"][4]["board"]["result"]["rows"]["OW-F"].__setitem__(
                2, 0
            )
        )
        self.reject(
            lambda s, r: r["quote"]["result"]["rows"]["OW-A"].__setitem__(1, 4001)
        )
        self.reject(lambda s, r: r["public"]["result"].update(zone="63122"))

    def test_corrupt_costs(self):
        self.reject(lambda s, r: r.update(input=r["input"] + 1))
        self.reject(lambda s, r: r["quote"]["trace"][0].__setitem__(3, 0))
        self.reject(lambda s, r: s["metrics"][1].__setitem__(3, 0))
        self.reject(lambda s, r: s["metrics"].append(s["metrics"][-1]))

    def test_equal_length_substitution(self):
        def wrong_html(shop, row):
            item = row["sale"]["catalog"]["OW-A"]
            original = item["html"]
            item["html"] = original.replace("96,000", "97,000")
            self.assertNotEqual(original, item["html"])
            self.assertEqual(len(original), len(item["html"]))

        def wrong_json(shop, row):
            target = next(r for r in shop["trials"] if r["format"] == "json")
            offer = target["sale"]["catalog"]["OW-A"]["offer"]
            self.assertEqual(offer["priceCurrency"], "KRW")
            offer["priceCurrency"] = "USD"

        self.reject(wrong_html)
        self.reject(wrong_json)

    def test_crossed_controls(self):
        self.reject(lambda s, r: r.update(join=4))
        self.reject(lambda s, r: r.update(quote=s["trials"][0]["quote"]))
        self.reject(lambda s, r: r["decisions"]["OW-F"].__setitem__(2, False))
        self.reject(lambda s, r: r["frames"][1][0].__setitem__(1, "OW-C"))

    def test_aggregate_is_bound_to_capture(self):
        from pathlib import Path

        packet = study.capture.path("first").read_bytes()
        # Preserve valid JSON and the byte count to exercise the pin itself.
        forged = packet.replace(b"96000", b"96001", 1)
        self.assertNotEqual(packet, forged)
        with (
            patch.object(Path, "read_bytes", return_value=forged),
            self.assertRaises(ValueError),
        ):
            study.load("first")

    def test_uninterrupted_half_second_required(self):
        row = deepcopy(self.shop["trials"][self.sample()])
        start = row["sale"]["base"] * 1000 * study.MS
        faces = [g[0] for g in row["frames"] if g[0][1] == "OW-A"]
        self.assertGreater(len(faces), 20)
        counts = Counter()
        self.assertIn("OW-A", study.visible(row, start, set(row["issued"]), counts))
        faces[len(faces) // 2][1] = "unknown"
        self.assertNotIn(
            "OW-A", study.visible(row, start, set(row["issued"]), Counter())
        )
