"""Compare every first-notice policy and exercise bad-promise sensitivity."""

import io
import unittest
import zipfile
from collections import Counter
from copy import deepcopy
from itertools import combinations

from optional import catch_renew_dropstart as study
from optional import catch_renew_dropstart_kit as kit
from optional import catch_renew_dropstart_risk as attached
from tools import offerwatch_renew_dropstart_risk as risk


class DropStart(unittest.TestCase):
    def test_overall(self):
        data = study.frozen()
        groups = study.report(data)
        allrows = groups["all"]
        self.assertEqual(allrows["current"], allrows["basic"])
        self.assertEqual(allrows["current"], allrows["dates"])
        self.assertEqual(allrows["markup"], allrows["json"])
        for row, total, errors in zip(
            allrows.values(),
            (20, 20, 20, 12, 24, 24, 24),
            (0, 0, 0, 48, 24, 24, 0),
            strict=True,
        ):
            self.assertEqual(
                (row["eligible"], row["valid"], row.get("wrong", 0)),
                (30, total, errors),
            )
        self.assertEqual(groups["fixed1"]["firm"]["valid"], 12)
        self.assertEqual(groups["fixed1"]["firm"]["beforeResume"], 10)
        self.assertEqual(groups["change1"]["firm"]["valid"], 4)
        self.assertEqual(groups["change1"]["json"]["wrong"], 24)
        self.assertEqual(groups["gap780"]["firm"]["valid"], 4)
        self.assertEqual(groups["250"]["firm"]["valid"], 18)

    def test_balance(self):
        doc = study.frozen()
        left, right = doc["runs"]
        for a, b in zip(left["cases"], reversed(right["cases"]), strict=True):
            self.assertNotEqual(a["restart"], b["restart"])
            for k in ("scene", "gap", "fixed"):
                self.assertEqual(a[k], b[k])
            for row in (a, b):
                self.assertEqual(study.first(row, "json"), study.first(row, "markup"))
                self.assertEqual(study.first(row, "current"), study.first(row, "basic"))

    def test_tamper(self):
        doc = study.frozen()
        plan = study.live.design(1)[0]
        for field in (
            "future",
            "amount",
            "event",
            "cart",
            "html",
            "sample",
            "promised",
            "late",
        ):
            c = deepcopy(doc["runs"][0]["cases"][0])
            if field == "future":
                c["plan"]["close"] += 1
            elif field == "amount":
                c["check"]["amount"] = 106000
            elif field == "event":
                c["worker"][2]["op"] = "alarm"
            elif field == "cart":
                c["fresh"]["at"] -= 1
            elif field == "html":
                c["packet"]["markup"] = c["packet"]["markup"].replace(
                    "105000", "105001"
                )
            elif field == "sample":
                c["samples"][0]["values"][0] = 1
            elif field == "promised":
                c["fixed"] = not c["fixed"]
            else:
                c["resume"] = c["stop"]
            with self.assertRaises(ValueError, msg=field):
                study.audit_case(c, plan, 0)

    def test_first_amount_deadline(self):
        c = study.frozen()["runs"][0]["cases"][0]
        p = c["plan"]
        self.assertEqual(study.status(c, None), "missed")
        for t, slack, status in [
            (p["open"] - 1, 0, "wrong"),
            (p["open"], 0, "valid"),
            (p["close"] - 100, 100, "valid"),
            (p["close"] - 99, 100, "late"),
            (p["close"], 0, "wrong"),
        ]:
            self.assertEqual(study.status(c, (t, 105000), slack), status)
        self.assertEqual(study.status(c, (p["open"], 105001)), "wrong")

    def test_risk_choice_counts(self):
        rows = risk.parse(attached.sample())
        result = risk.report(rows)
        self.assertEqual(result["tagged"], (24, 0))
        self.assertEqual(result["all"], (24, 24))
        self.assertEqual(sum(v["ways"] for v in result["falseTags"]), 2**24)
        self.assertEqual(result["falseTags"][2]["change"][1]["nonpositive"], 6)
        summary = risk.summary(result)["falseTags"]["costs"]
        self.assertEqual(summary[1], {"min": 2, "max": 4, "sum": 4})
        self.assertEqual(summary[5]["max"], 1)
        self.assertEqual(result["lostTags"][-1]["valid"], [20, 20])

    def test_paired_effects_brute_force(self):
        rows = [
            ("valid", "wrong"),
            ("quiet", "wrong"),
            ("wrong", "valid"),
            ("missed", "valid"),
            ("quiet", "quiet"),
            ("valid", "wrong"),
        ]
        expected = Counter()
        for n in range(len(rows) + 1):
            for case in combinations(range(len(rows)), n):
                delta = [
                    sum(int(rows[i][1] == k) - int(rows[i][0] == k) for i in case)
                    for k in ("valid", "wrong")
                ]
                expected[n, *delta] += 1
        self.assertEqual(risk.shifts(rows), expected)

    def test_invalid_input(self):
        header = b"fixed,changed,wait,early\n"
        for raw in (
            b"",
            header,
            b"ignored\n1,0,valid,valid",
            header + b"1,1,quiet,missed",
            header + b"1,0,?,wrong",
            header + b"1,2,valid,valid",
            header + 81 * b"1,1,wrong,wrong\n",
        ):
            with self.assertRaises(ValueError):
                risk.parse(raw)

    def test_bundle(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 6)
            self.assertEqual(z.read("paired.csv"), attached.sample())
            self.assertNotIn(b"../docs/", z.read("README.ko.md"))
            self.assertIn(b"offerwatch_renew_dropstart.cjs", z.read("DropStart.cjs"))
