"""Run the released exercise in isolated child processes without a store."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CMD = [sys.executable, "-I", "-B", str(ROOT / "examples/lantern/clock.py")]


class Clock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = json.loads(subprocess.check_output(CMD, timeout=90))
        cls.jobs = {(r["case"], r["rule"]): r for r in cls.out["jobs"]}

    def test_results(self):
        self.assertIs(self.out["synthetic"], True)
        self.assertIs(self.out["stableReplay"], True)
        self.assertEqual(self.out["externalDeliveries"], 0)
        self.assertEqual(len(self.jobs), 23)
        self.assertEqual(len(self.out["jobs"]), 23)
        for r in self.jobs.values():
            self.assertIn(r["carts"], (0, 1))
            self.assertEqual(r["krw"], 94200 if r["state"] == "matched" else None)
            if r["state"] == "matched":
                self.assertEqual(r["carts"], 1)

    def test_cross(self):
        for case, early in {
            "steady": {"first"},
            "short": {"first", "both", "end"},
            "depleted": {"first", "both"},
            "stillAvailable": {"first", "both"},
        }.items():
            for rule in ("first", "scheduled", "end", "both"):
                r = self.jobs[case, rule]
                self.assertEqual(r["due"], 0 if rule in early else 4)
                if case in ("short", "depleted") and rule not in early:
                    self.assertEqual(
                        r["state"], "expired" if case == "short" else "depleted"
                    )
                    self.assertEqual(r["carts"], 0)
                else:
                    self.assertEqual(r["state"], "matched")

    def test_redelivery_and_revocation(self):
        for case, expected in {
            "crash": ("claimed", 0),
            "revoked": ("revoked", 0),
            "during": ("revoked", 1),
            "wrongWatch": ("hold", 1),
            "failedCart": ("hold", 1),
            "gone": ("hold", 1),
            "changed": ("unbound", 0),
        }.items():
            r = self.jobs[case, "first"]
            self.assertEqual((r["state"], r["carts"]), expected)

    def test_no_path_argument(self):
        self.assertNotEqual(
            subprocess.run(
                CMD + ["ignored"], capture_output=True, timeout=8, check=False
            ).returncode,
            0,
        )

    def test_cli_clock(self):
        # Separate wall-clock smoke check for the reader invoked in the demo.
        for action, state in [("choose", "verify"), ("confirm", "matched")]:
            raw = subprocess.check_output(
                ["node", "examples/lantern/demo.cjs", action, "cap"],
                cwd=ROOT,
                timeout=10,
            )
            verdict = json.loads(
                subprocess.check_output(
                    ["node", "tools/lantern.cjs"], input=raw, cwd=ROOT, timeout=10
                )
            )
            self.assertEqual(verdict["state"], state)
            self.assertEqual(verdict["id"], 25)
            self.assertEqual(verdict.get("minimum", verdict.get("total")), 94200)


if __name__ == "__main__":
    unittest.main()
