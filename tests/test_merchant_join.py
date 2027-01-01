"""Exercise the local UTC control without a store, permissions or pilot outcomes."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot.merchant_cases import assignments, batch
from pilot.merchant_join import Invalid, compare
from tools.woo_dates import HEADER


def panel(rows):
    return ("\n".join(",".join(row) for row in [HEADER, *rows]) + "\n").encode()


START = "2032-02-29T12:00:00Z"
END = "2032-02-29T12:00:01Z"
NEXT = "2032-02-29T12:00:02Z"
LAST = "2032-02-29T12:00:03Z"
PLAN = panel(
    [("PRIVATE1", START, END), ("PRIVATE2", START, END), ("PRIVATE3", START, END)]
)
SAVED = panel([("PRIVATE3", NEXT, LAST), ("PRIVATE1", END, NEXT)])


class MerchantJoin(unittest.TestCase):
    def test_synthetic_storage_simulation_on_each_blinded_batch(self):
        # Unit-test fixtures only. An operator must collect a fresh store snapshot.
        seed = "74" * 32
        for _, campaign, _, _, code in assignments(seed):
            plan, drafts, key = batch(seed, campaign, code)
            simulation = [(r[0], *r[-2:]) for r in reversed(drafts)]
            missing = [i for i, r in enumerate(key, 1) if r[5] == "missing"]
            result = compare(
                panel(plan), panel(simulation), observed_rows=100, missing_rows=missing
            )
            expected = [
                {
                    "plan_row": i,
                    "cause": row[5],
                    "disjoint": {"": None, 0: False, 1: True}[row[6]],
                }
                for i, row in enumerate(key, 1)
                if row[5] != "match"
            ]
            self.assertEqual(
                result,
                {"scope": "observer_csv_only", "checked_rows": 100, "issues": expected},
            )
            self.assertEqual(len(result["issues"]), 20)

    def test_inclusive_seconds_and_no_disclosure(self):
        result = compare(PLAN, SAVED, observed_rows=3, missing_rows=(2,))
        self.assertEqual(
            result["issues"],
            [
                {"plan_row": 1, "cause": "shifted", "disjoint": False},
                {"plan_row": 2, "cause": "missing", "disjoint": None},
                {"plan_row": 3, "cause": "shifted", "disjoint": True},
            ],
        )
        snapshot = b"\xef\xbb\xbf" + PLAN.replace(b"\n", b"\r\n")
        self.assertEqual(compare(PLAN, snapshot, observed_rows=3)["issues"], [])

    def test_scope_requires_exact_confirmation(self):
        for n, missing in [(2, (2,)), (3, ()), (3, (1,)), (3, (2, 2)), (3, (2, 4))]:
            with self.assertRaises(Invalid):
                compare(PLAN, SAVED, observed_rows=n, missing_rows=missing)
        for bad in [
            SAVED.replace(b"PRIVATE1", b"OTHER"),
            SAVED.replace(b"PRIVATE1", b"private1"),
        ]:
            with self.assertRaises(Invalid):
                compare(PLAN, bad, observed_rows=3, missing_rows=(2,))

    def test_reject_noncanonical_and_ambiguous_panels(self):
        for bad in [
            b"",
            b"\xff",
            PLAN + b"\n",
            b"x" * 16385,
            PLAN.replace(b"SKU,", b"Name,"),
            PLAN.replace(b"PRIVATE1", b'"PRIVATE1"'),
            PLAN.replace(b"PRIVATE1", b"+formula"),
            PLAN.replace(b"PRIVATE1", b"private2"),
            PLAN.replace(b"PRIVATE1", b"a" * 65),
            PLAN.replace(b"PRIVATE1", b"OTHER,5"),
            PLAN.replace(b"T12:00:00Z", b"T12:00Z"),
            PLAN.replace(b"Z", b"+00:00"),
            PLAN.replace(b"2032-", b"2031-"),
            PLAN.replace(END.encode(), b""),
            PLAN.replace(END.encode(), START.encode()),
            panel([(str(i), START, END) for i in range(101)]),
        ]:
            with self.assertRaises(Invalid):
                compare(PLAN, bad, observed_rows=3)
            with self.assertRaises(Invalid):
                compare(bad, PLAN, observed_rows=3)

    def test_cli_quiet_on_partial_input_and_rejects_same_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "PRIVATE-plan.csv"
            saved = root / "PRIVATE-saved.csv"
            plan.write_bytes(PLAN)
            saved.write_bytes(SAVED)
            cmd = [sys.executable, "-B", "-m", "pilot.merchant_join", str(plan)]
            args = ["--observed-rows", "3", "--missing-rows", "2"]
            result = subprocess.run(
                [*cmd, str(saved), *args], capture_output=True, check=True
            )
            self.assertEqual(
                json.loads(result.stdout),
                compare(PLAN, SAVED, observed_rows=3, missing_rows=(2,)),
            )
            self.assertNotIn(b"PRIVATE", result.stdout + result.stderr)
            for name in ["key.csv", "import.csv"]:
                (root / name).write_bytes(SAVED)
            for path, flags in [
                (plan, args),
                (saved, []),
                (saved, args[:2]),
                (root / "PRIVATE-absent.csv", args),
                (root / "key.csv", args),
                (root / "import.csv", args),
                (saved, ["--observed-rows", "PRIVATE"]),
            ]:
                failure = subprocess.run(
                    [*cmd, str(path), *flags], capture_output=True, check=False
                )
                self.assertEqual(failure.returncode, 2)
                self.assertEqual(failure.stdout, b"")
                self.assertNotIn(b"PRIVATE", failure.stderr)
