import json
import subprocess
import sys
import unittest
from pathlib import Path

from docs.downloads import offerwatch_rate as tool
from optional import markup_shipping as lab
from optional import markup_shipping_policy as policy


class RateTest(unittest.TestCase):
    def test_gap_comes_from_the_registered_cart(self):
        # The posted charge is 7 but the original cart adds 9. The first
        # subsequent quote is 10. Only 9 avoids both an early and a late miss.
        data = (
            tool.HEADER
            + """
a,2,0,100,100,7,109
a,2,1,100,93,10,103
a,2,2,100,91,9,100
"""
        )
        summary = tool.analyze(data.encode())
        self.assertEqual(summary["registered_gap_vs_first"], {"gained": 1, "lost": 0})
        self.assertEqual(summary["current_vs_registered_gap"], {"gained": 0, "lost": 0})
        for name in ("registered_gap", "reserve", "current"):
            self.assertEqual(summary["policies"][name]["first_hit"], 1)
        self.assertEqual(summary["policies"]["one_read_old"]["hits"], 0)

    def test_reserve_cannot_predict_when_a_watch_ends(self):
        data = (
            tool.HEADER
            + """
a,1,0,100,100,9,109
a,1,1,100,98,1,99
b,2,0,100,100,9,109
b,2,1,100,98,1,99
b,2,2,100,98,2,100
"""
        )
        summary = tool.analyze(data.encode())
        self.assertEqual(summary["registered_gap_vs_first"], {"gained": 0, "lost": 2})
        self.assertEqual(summary["current_vs_registered_gap"], {"gained": 2, "lost": 0})
        self.assertEqual(
            summary["policies"]["reserve"],
            {"checks": 1, "eligible": 2, "hits": 1, "first_hit": 0},
        )

    def test_three_examples(self):
        result = tool.analyze(tool.EXAMPLE.encode())
        self.assertEqual(result["watches"], 3)
        self.assertEqual(result["eligible"], 2)
        self.assertEqual(result["current_vs_first"], {"gained": 1, "lost": 0})
        self.assertEqual(result["quote_mismatches"], 1)
        self.assertEqual(result["policies"]["retry"]["checks"], 4)
        self.assertEqual(result["policies"]["current"]["checks"], 3)
        self.assertNotIn("sample1", json.dumps(result))

    def test_wrong_rate_and_one_won(self):
        lines = tool.EXAMPLE.splitlines()
        lines[5] = lines[5].replace(",2500,", ",2501,")
        result = tool.analyze(("\ufeff" + "\r\n".join(lines)).encode())
        self.assertEqual(result["current_vs_first"], {"gained": 1, "lost": 1})
        self.assertEqual(result["policies"]["current"]["hits"], 1)
        self.assertEqual(result["policies"]["one_read_old"]["hits"], 1)
        self.assertEqual(result["policies"]["one_won_high"]["hits"], 0)

    def test_incomplete_and_ambiguous_rows(self):
        sample = tool.EXAMPLE
        for data in (
            sample.replace("watch", "user"),
            sample.replace(",2,0,", ",2,1,", 1),
            sample.replace("sample1", "=private"),
            sample.replace("sample2", "sample1"),
            sample.replace("2500,100000", "-1,100000"),
            sample.replace("2500,100000", "2500,1100"),
            sample.replace("111000,0,111000", "100000,0,100000"),
            sample.replace("100000,97500", "100001,97500"),
            sample.replace("sample1,2,2", "sample1,1,2"),
            sample.replace("sample1,2,", "sample1,3,"),
            sample.rstrip().rsplit("\n", 1)[0],
            sample + "\n",
            sample * 20000,
        ):
            with self.assertRaises(ValueError):
                tool.analyze(data.encode())

    def test_all_recorded_watches(self):
        csv = [tool.HEADER]
        for run in lab.RUNS:
            raw = json.loads(lab.measured(run).read_bytes())
            pages = lab.pages(raw["pages"])
            for i, phases in enumerate(lab.ROUNDS):
                for key in lab.KEYS:
                    for j, phase in enumerate(phases):
                        row = pages[phase, key]
                        csv.append(
                            ",".join(
                                map(
                                    str,
                                    [
                                        run + str(i) + key,
                                        len(phases) - 1,
                                        j,
                                        lab.LIMIT,
                                        row["unit"],
                                        row["shipping"],
                                        row["total"],
                                    ],
                                )
                            )
                        )
        doc = tool.analyze("\n".join(csv).encode())
        self.assertEqual(doc["policies"], policy.report()["policies"])
        self.assertEqual(doc["current_vs_first"], {"gained": 8, "lost": 0})
        self.assertEqual(doc["quote_mismatches"], 0)
        for mode, arm in [("first", "A"), ("current", "C"), ("retry", "retry")]:
            expected = lab.report()["web"]["totals"][arm]
            self.assertEqual(doc["policies"][mode]["checks"], expected["checks"])
            self.assertEqual(
                doc["policies"][mode]["hits"],
                expected["received"] + expected["invalid"],
            )

    def test_local_command(self):
        def call(*args, data=b""):
            return subprocess.run(
                [sys.executable, "-I", "-B", "-S", Path(tool.__file__), *args],
                input=data,
                check=False,
                capture_output=True,
            )

        self.assertEqual(call().returncode, 2)
        csv = call("--example-csv")
        self.assertEqual(csv.stdout, tool.EXAMPLE.encode())
        demo = call("--demo")
        self.assertEqual(demo.returncode, 0)
        self.assertEqual(call(data=csv.stdout).stdout, demo.stdout)
        for bad in [b"private", b"\xff", b"x" * (tool.MAX_BYTES + 1)]:
            failed = call(data=bad)
            self.assertEqual(failed.returncode, 2)
            self.assertFalse(failed.stdout)
            self.assertNotIn(b"private", failed.stderr)
