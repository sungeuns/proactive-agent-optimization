import json
import unittest
from pathlib import Path

from tools import offerwatch_renew_readycast_audit as tool

SAMPLE = Path(__file__).resolve().parents[1] / "examples/renew-readycast/paired.csv"
LINE = "A01,C,1,1000,0,10,20,30,500,500,1,1"


class Timing(unittest.TestCase):
    def report(self, *rows):
        return tool.summarize(
            ("\ufeff" + tool.HEADER + "\r\n" + "\r\n".join(rows)).encode()
        )

    def test_comparable_and_counts(self):
        summary = tool.summarize(SAMPLE.read_bytes())
        self.assertNotIn("A01", json.dumps(summary))
        self.assertEqual(
            (summary["cases"], summary["comparable"], summary["excluded"]), (8, 6, 2)
        )
        a, b = [summary["methods"][m] for m in ["CAST", "POLL"]]
        self.assertEqual(
            [a["hits"], b["hits"], a["eligible"], b["eligible"]], [4, 2, 5, 5]
        )
        self.assertEqual(
            [a["false"], a["duplicates"], a["short"], b["unobserved"], b["false"]],
            [1, 1, 1, 1, 1],
        )
        self.assertEqual(a["missingRows"], 1)
        self.assertEqual(b["stageMs"]["receive"]["n"], 5)
        self.assertEqual(
            summary["pairs"][0],
            {"left": "CAST", "right": "POLL", "leftOnly": 2, "rightOnly": 0, "both": 2},
        )

    def test_visible_boundaries(self):
        for before, after, hit in [(500, 500, 1), (501, 500, 0), (500, 499, 0)]:
            row = LINE.replace(",500,500,", f",{before},{after},").replace(
                "A01", '"A01"'
            )
            self.assertEqual(self.report(row)["methods"]["C"]["hits"], hit)
        row = "A01,C,1,1000,0,10,20,30,,,,"
        self.assertEqual(self.report(row)["comparable"], 0)
        self.assertEqual(self.report(row + "0")["methods"]["C"]["missed"], 1)

    def test_reject_inconsistent(self):
        for rows in [
            (LINE, LINE),
            (LINE, LINE.replace(",C,1,", ",D,0,")),
            (LINE, LINE.replace(",C,1,1000", ",D,1,2000")),
        ]:
            with self.assertRaises(ValueError):
                self.report(*rows)
        for row in [
            "",
            LINE + ",",
            LINE.replace("A01", "=email"),
            LINE.replace(",10,", ",31,"),
            LINE.replace(",500,500,", ",,500,"),
            LINE[:-1] + "0",
            LINE[:-1] + "10001",
            LINE.replace(",10,", ",010,"),
        ]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.report(row)

    def test_unknowns_not_charged_to_anyone(self):
        rows = [LINE, LINE.replace("C", "D").split(",500,")[0] + ",,,,"]
        report = self.report(*rows)
        self.assertEqual(report["comparable"], 0)
        self.assertEqual(report["methods"]["D"]["unobserved"], 1)
        self.assertEqual(report["methods"]["C"]["eligible"], 0)
