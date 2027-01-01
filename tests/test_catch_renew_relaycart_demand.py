"""Aggregate-only demand model, including threshold costs before a public quote opens."""

import io
import json
import subprocess
import sys
import unittest
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_relaycart_demand as demand

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "examples/renew-relaycart/demand.csv"
HEADER = "requests,unshareable,group_1,group_2\n"


class RelayDemand(unittest.TestCase):
    def test_examples(self):
        demand.self_test()
        with CSV.open() as rows:
            d = demand.estimate(rows, expected_requests=177)
        self.assertEqual(d["unshareable"], 16)
        self.assertEqual(d["groupCartFloor"], 26)
        self.assertEqual(d["onePerGroup"]["allChecks"], 36)
        self.assertEqual(d["cheapestSnapshot"]["allChecks"], 34)
        self.assertEqual(d["snapshotEvent"]["10"]["allChecks"], 35)
        self.assertEqual(d["snapshotGroup"]["10"]["allChecks"], 38)
        self.assertEqual(d["onlineGroup"]["10"]["allChecks"], 74)
        self.assertEqual(d["onlineGroup"]["100"]["netChecksSaved"], -1)

    def test_individual_only(self):
        d = demand.estimate(io.StringIO(HEADER + "20,20,0,0\n"), 3)
        self.assertEqual(d["individual"], d["cheapestSnapshot"])
        self.assertEqual(d["groupCartFloor"], 20)
        self.assertEqual(d["largestAuthorizedGroup"], 0)
        self.assertEqual(d["onePerGroup"]["publicCarts"], 0)

    def test_separate_windows_and_reconciliation(self):
        text = HEADER + "5,0,5,0\n5,0,5,0\n"
        d = demand.estimate(io.StringIO(text), expected_requests=10)
        self.assertEqual(d["groupCartFloor"], 2)
        self.assertEqual(d["atLeast"]["10"]["requests"], 0)
        self.assertEqual(d["onlineGroup"]["10"]["allChecks"], 10)
        with self.assertRaises(ValueError):
            demand.estimate(io.StringIO(text), expected_requests=5)

    def test_grid_against_arrival_by_arrival_simulation(self):
        for a, b, u, k in product(
            (0, 1, 2, 3, 9, 10, 11, 99, 100, 101), range(5), range(3), (1, 2, 4)
        ):
            n = a + b + u
            if not n:
                continue
            d = demand.estimate(io.StringIO(HEADER + f"{n},{u},{a},{b}\n"), k)
            self.assertEqual(
                d["cheapestSnapshot"]["allChecks"], u + min(a, 1 + k) + min(b, 1 + k)
            )
            for cut in demand.THRESHOLDS:
                first = u
                shared = 0
                for size in (a, b):
                    for x in range(1, size + 1):
                        if x < cut:
                            first += 1
                        elif x == cut:
                            shared += 1
                m = d["onlineGroup"][str(cut)]
                self.assertEqual(m["individualCarts"], first)
                self.assertEqual(m["publicCarts"], shared)
                self.assertEqual(m["allChecks"], first + shared * (1 + k))
                self.assertEqual(m["netChecksSaved"], n - m["allChecks"])
                self.assertGreaterEqual(
                    m["allChecks"], d["snapshotGroup"][str(cut)]["allChecks"]
                )
                self.assertGreaterEqual(
                    d["snapshotGroup"][str(cut)]["allChecks"],
                    d["cheapestSnapshot"]["allChecks"],
                )

    def test_rejects_private_fields_and_bad_totals(self):
        for text in (
            "",
            HEADER,
            HEADER + "0,0,0,0\n",
            HEADER + "3,1,3,0\n",
            HEADER + "3,0,1,1\n",
            HEADER + "2,0,-1,3\n",
            HEADER + "1,0,1,0,2\n",
            HEADER + "1,0,1.0,0\n",
            HEADER.replace("group_2", "group_1") + "1,0,1,0\n",
            HEADER.replace("group_2", "owner") + "1,0,1,0\n",
        ):
            with self.assertRaises(ValueError):
                demand.estimate(io.StringIO(text))
        for k in (0, -1, False, 2.5):
            with self.assertRaises(ValueError):
                demand.estimate(io.StringIO(HEADER + "2,0,1,1\n"), k)

    def test_zip_entrypoint(self):
        cmd = [sys.executable, "-B", "-S", demand.__file__]
        subprocess.run([*cmd, "--self-test"], check=True, capture_output=True)
        response = subprocess.run(
            [*cmd, "-", "--marker-checks", "2"],
            input=HEADER + "6,1,5,0\n",
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(response.stdout)["onePerGroup"]["allChecks"], 4)
        error = subprocess.run(
            [*cmd, "-"],
            check=False,
            input=HEADER + "1,0,not-a-count,0\n",
            text=True,
            capture_output=True,
        )
        self.assertNotEqual(error.returncode, 0)
        self.assertFalse(error.stdout)
        self.assertNotIn("not-a-count", error.stderr)


if __name__ == "__main__":
    unittest.main()
