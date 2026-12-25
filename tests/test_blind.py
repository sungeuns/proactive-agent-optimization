import json
import subprocess
import sys
import unittest
from pathlib import Path

from pao.conformance import blind_suite, check, execute, without_answers

ROOT = Path(__file__).resolve().parents[1]


class AnonymousCases(unittest.TestCase):
    def test_python_observed_revisions(self):
        suite = blind_suite()
        traces = {c["id"]: execute(suite, c, revisions=True) for c in suite["cases"]}
        self.assertEqual(check(suite, traces, revisions=True), [])
        self.assertEqual(sum(map(len, traces.values())), 8)
        self.assertIn([6], traces.values())
        idx = next(i for i, t in traces.items() if t == [6])
        traces[idx] = [2]
        self.assertEqual(check(suite, traces, revisions=True), [idx])
        traces[idx] = [True]
        with self.assertRaises(ValueError):
            check(suite, traces, revisions=True)

    def test_unlabeled_export_and_node(self):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "pao.conformance", "--blind"],
            text=True,
            capture_output=True,
            check=True,
            cwd=ROOT,
            timeout=10,
        )
        export = json.loads(result.stdout)
        self.assertEqual(export, without_answers(blind_suite()))
        self.assertEqual(len(export["cases"]), 21)
        for c in export["cases"]:
            self.assertEqual(set(c), {"id", "approved", "kind", "steps"})
            self.assertRegex(c["id"], r"^r\d{3}$")
        for revisions in (True, False):
            run = subprocess.run(
                ["node", "examples/decision.cjs", "-"]
                + (["--revisions"] if revisions else []),
                input=result.stdout,
                capture_output=True,
                text=True,
                check=True,
                cwd=ROOT,
                timeout=10,
            )
            self.assertEqual(
                check(blind_suite(), json.loads(run.stdout), revisions=revisions), []
            )
