"""Check the offline no-cart sweep and its two different denominators."""

import unittest
from copy import deepcopy

from optional import markup_depth as lab


class DepthTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lab.parse(lab.MEASURED.read_bytes())

    def test_lengths_and_triplets(self):
        doc = lab.report()
        lab.exact(lab.parse(lab.OUT.read_bytes()), doc)
        self.assertEqual(len(doc["rows"]), 30)
        self.assertEqual(doc["totals"]["n"], 360)
        self.assertEqual(doc["totals"]["triplets"], 120)
        for group in doc["rows"]:
            rows = [
                r["arms"]
                for r in self.data["rows"]
                if all(group[k] == r[k] for k in ("length", "placement"))
            ]
            arms = [arm for row in rows for arm in row.values()]
            self.assertEqual(group["triplets"], 4)
            self.assertEqual(group["n"], 12)
            for k in ("standalone", "truncated", "ld"):
                self.assertEqual(group[k], sum(a[k] for a in arms))
            self.assertEqual(
                group["quotes_present"], sum(a["quotes"] > 0 for a in arms)
            )
            self.assertLessEqual(group["standalone"], group["quotes_present"])
            for key, metric in (
                ("sha256", "raw_equal"),
                ("normalized", "normalized_equal"),
            ):
                self.assertEqual(
                    group[metric],
                    sum(
                        row["A"][key] == row["B"][key] == row["C"][key] for row in rows
                    ),
                )
            self.assertLessEqual(group["raw_equal"], group["normalized_equal"])
        for k, value in doc["totals"].items():
            self.assertEqual(value, sum(group[k] for group in doc["rows"]))

    def test_corrupt_schedule_budget_or_evidence(self):
        def arms(d):
            return d["rows"][0]["arms"]

        for i, edit in enumerate(
            (
                lambda d: d.update(plan_sha256=""),
                lambda d: d.update(version="other"),
                lambda d: d.update(orders=False),
                lambda d: d.update(cartCount=1),
                lambda d: d.update(gets=359),
                lambda d: d["rows"].pop(),
                lambda d: d["rows"].reverse(),
                lambda d: d["rows"][0].update(length=True),
                lambda d: d["rows"][1].update(mode="markdown"),
                lambda d: arms(d).pop("C"),
                lambda d: arms(d)["B"].update(input=arms(d)["A"]["input"]),
                lambda d: arms(d)["A"].update(input=arms(d)["A"]["input"] - 1),
                lambda d: arms(d)["C"].update(input=800 * 1024 + 1),
                lambda d: arms(d)["C"].update(normalized="bad"),
                lambda d: arms(d)["C"].update(standalone=1),
                lambda d: arms(d)["C"].update(standalone=True, quotes=0),
                lambda d: arms(d)["C"].update(gets=True),
                lambda d: arms(d)["C"].update(
                    sha256=arms(d)["A"]["sha256"], normalized="0" * 64
                ),
            )
        ):
            with self.subTest(edit=i):
                data = deepcopy(self.data)
                edit(data)
                with self.assertRaises(ValueError):
                    lab.audit(data)
