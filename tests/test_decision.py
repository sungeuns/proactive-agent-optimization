"""Cross-check the independent Node decision example, without a live provider."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "examples" / "decision.cjs"
FIXTURES = RUNNER.with_name("vectors.json")


def node(*args, fixture=None, check=True):
    return subprocess.run(
        ["node", str(RUNNER), *args],
        text=True,
        input=None if fixture is None else json.dumps(fixture),
        capture_output=True,
        timeout=10,
        check=check,
    )


class Decision(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(FIXTURES.read_text(encoding="utf-8"))

    def test_cli_matches_python_comparator(self):
        output = node().stdout
        self.assertEqual(len(json.loads(output)), 18)
        with TemporaryDirectory() as folder:
            counts = Path(folder) / "counts.json"
            counts.write_text(output, encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "pao.conformance",
                    "--compare",
                    str(counts),
                ],
                cwd=ROOT,
                check=False,
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertIn("18 of 18", result.stdout)

    def test_results_follow_state_not_labels(self):
        original = json.loads(node().stdout)
        case = self.fixture["cases"][0]
        case["expected"] = 0
        with TemporaryDirectory() as folder:
            mutated = Path(folder) / "altered.json"
            mutated.write_text(json.dumps(self.fixture), encoding="utf-8")
            self.assertEqual(json.loads(node(str(mutated)).stdout), original)
        del case["expected"]
        case["steps"][0][1] = self.fixture["watch"]["ceiling"] + 1
        changed = json.loads(node("-", fixture=self.fixture).stdout)
        self.assertEqual(changed, {**original, case["id"]: 0})

    def test_new_scenarios_without_labels(self):
        self.fixture["watch"]["ttl"] = 600
        queued = ["queue", 699999]
        scenarios = [
            ([queued], 1),
            ([queued, ["advance", 299], ["flush"]], 1),
            ([queued, ["advance", 300]], 0),
            ([queued, ["price", 710000]], 0),
            ([queued, ["sibling", 720000]], 1),
            ([queued, ["usd", 5]], 0),
            ([queued, ["expired", 650000]], 0),
            ([["advance", 599], queued, ["advance", 1]], 0),
            ([["advance", 599], queued, ["flush"], ["revoke"]], 1),
            ([queued, queued, ["flush"], ["price", 650000]], 1),
        ]
        self.fixture["cases"] = [
            {"id": str(i), "approved": True, "kind": "price", "steps": steps}
            for i, (steps, _) in enumerate(scenarios)
        ]
        result = json.loads(node("-", fixture=self.fixture).stdout)
        self.assertEqual(result, {str(i): n for i, (_, n) in enumerate(scenarios)})

    def test_invalid_cases_emit_no_partial_results(self):
        for patch in (
            {"id": self.fixture["cases"][0]["id"]},
            {"approved": "true"},
            {"steps": [["advance", -1]]},
            {"steps": [["price", 0]]},
            {"steps": [["price", 700000.5]]},
            {"steps": [["purchase", 700000]]},
        ):
            with self.subTest(patch=patch):
                cases = self.fixture["cases"]
                data = {**self.fixture, "cases": [cases[0], {**cases[1], **patch}]}
                result = node("-", fixture=data, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
