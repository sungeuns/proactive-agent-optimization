"""Replay raw store traffic and visual evidence from both timing trials."""

import base64
import hashlib
import json
import unittest

from optional import shift_check as c
from tools import shift_kit, shift_page


class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trials = c.report()

    def test_zip_and_embedded_evidence(self):
        self.assertEqual(self.trials, json.loads(c.RESULT.read_bytes()))
        self.assertEqual(shift_page.render(), shift_page.PAGE.read_text())
        page = shift_page.PAGE.read_text()
        payload = page.split('id="archive" type="application/octet-stream">')[1].split(
            "</script>"
        )[0]
        self.assertEqual(base64.b64decode(payload, validate=True), shift_kit.package())
        records = page.split('id="data" type="application/json">')[1].split(
            "</script>"
        )[0]
        self.assertEqual(json.loads(records), self.trials)
        self.assertIn("connect-src 'none'", page)
        self.assertNotIn("<script src", page)

    def test_same_scenarios_and_eligibility(self):
        first, release = self.trials.values()
        self.assertNotEqual(first["kit"], release["kit"])
        self.assertEqual([first["cadence"], release["cadence"]], [10, 14])
        for group in self.trials.values():
            self.assertEqual(group["eligible"], 10)
            self.assertEqual(len(group["cases"]), 12)
            for name, row in group["cases"].items():
                self.assertEqual(row["eligible"], name not in ("cancel", "above"))
                self.assertEqual(row["start"], c.lab.CASES[name][-1])
                self.assertEqual(
                    row["methods"]["html"]["hit"], row["methods"]["regular"]["hit"]
                )
                for method, x in row["methods"].items():
                    self.assertIn(x["carts"], (0, 1))
                    self.assertEqual(
                        x["requests"] - 3 * x["carts"],
                        1 if method == "signal" and name == "cancel" else 2,
                    )
                    self.assertLessEqual(x["gap_ms"], 100)
                    if not row["eligible"]:
                        self.assertFalse(x["hit"])
                        self.assertEqual(x["carts"], 0)
                    if x["hit"]:
                        self.assertGreaterEqual(x["visible_ms"], 3000)
                        self.assertLess(
                            x["first_ms"] + x["visible_ms"], (row["start"] + 9) * 1000
                        )

    def test_successes_and_costs(self):
        for g, hits in zip(self.trials.values(), (3, 7), strict=True):
            self.assertEqual(g["totals"]["html"]["hit"], hits)
            self.assertEqual(g["totals"]["regular"]["hit"], hits)
            self.assertEqual(g["totals"]["latest"]["hit"], 10)
            self.assertEqual(g["totals"]["latest"]["requests"], 54)
            for mode, miss in (("resume", "offline"), ("signal", "slow")):
                self.assertEqual(
                    [
                        name
                        for name, r in g["cases"].items()
                        if r["eligible"] and not r["methods"][mode]["hit"]
                    ],
                    [miss],
                )
        cases = self.trials["release"]["cases"]
        for name in ("steady", "early", "restore"):
            for mode in ("html", "regular"):
                self.assertEqual(cases[name]["methods"][mode]["state"], "short")

    def test_first_notice_and_revisions(self):
        for g in self.trials.values():
            m = g["cases"]["reposted"]["methods"]
            self.assertEqual([x["used"] for x in m["latest"]["changes"]], [0, 1, 2])
            self.assertEqual([x["used"] for x in m["resume"]["changes"]], [0, 1])
            self.assertEqual(
                [x["next"] for x in m["latest"]["changes"][1:]], [7000, 14000]
            )
            self.assertFalse(m["one"]["hit"])
            self.assertTrue(m["resume"]["hit"])
            self.assertEqual(
                g["cases"]["relist"]["methods"]["one"]["changes"][-1]["change"],
                "fallback",
            )

    def test_tampered_records_rejected(self):
        sha = hashlib.sha256(shift_kit.package()).hexdigest()
        for change in (
            lambda x: x.update(kit=c.ORIGINAL_SHA),
            lambda x: x["edits"][1]["pair"]["admin"][0].update(sku="OTHER"),
            lambda x: x["edits"][1]["packet"].update(start=None),
            lambda x: x["edits"][1]["pair"]["products"][0]["productAttributes"][
                "salePrice"
            ].update(amountMicros="97500"),
            lambda x: x["last"]["result"].update(total=100001),
            lambda x: x["lanes"]["latest"]["processes"][0]["changes"].pop(),
            lambda x: x["lanes"]["latest"]["checks"][-1].update(reads=3),
            lambda x: x["lanes"]["regular"]["checks"][-1]["alerts"][0].update(
                total=90000
            ),
            lambda x: x["lanes"]["resume"]["checks"][-1]["private"].pop(),
            lambda x: x["lanes"]["signal"].update(arrived=x["epoch"]),
            lambda x: x["lanes"]["html"].update(frames=x["lanes"]["one"]["frames"]),
            lambda x: x["lanes"]["latest"].update(closed=x["finish"]),
        ):
            row = c.record("reposted", True)
            change(row)
            with self.assertRaises(ValueError):
                c.verify("reposted", row, sha, 14)
