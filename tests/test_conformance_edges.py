"""Small cross-language counterexamples, separate from both scored suites."""

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.conformance import blind_suite, check, execute, without_answers

ROOT = Path(__file__).resolve().parents[1]
WEEK = 604800
MAX = 9007199254740991
START = 1893456000  # 2030-01-01T00:00:00Z
ID = "7e5.1"  # Looks numeric but is a quoted identifier.


def fixture(*steps, ttl=60, ceiling=700000, approved=True, kind="price"):
    case = {"id": ID, "approved": approved, "kind": kind, "steps": steps}
    data = {
        "profile": "pao-offer-watch/0.2",
        "clock": "2030-01-01T00:00:00Z",
        "watch": {
            "merchant": "demo",
            "sku": "Q",
            "currency": "KRW",
            "ceiling": ceiling,
            "ttl": ttl,
        },
        "cases": [case],
    }
    return json.dumps(data)


def vectors():
    # None marks a malformed fixture. [] marks a valid, silent observation.
    sale = ["price", 700000]
    revoke = ["revoke"]
    yield fixture(sale), [2]
    yield fixture(["price", 700001]), []
    yield fixture(sale, ceiling=1000000), None
    yield fixture(revoke, sale, approved=False), []
    yield fixture(["queue", 700000], revoke, revoke, ["flush"]), []
    yield fixture(sale, revoke, revoke), [2]
    yield fixture(["advance", WEEK - 1], sale, ttl=WEEK), [3]
    yield fixture(["advance", WEEK], sale, ttl=WEEK), []
    yield fixture(["advance", WEEK], sale, ttl=WEEK + 1), None
    yield fixture(["advance", 0], sale, ttl=1), [3]
    yield fixture(sale, ttl=0), None
    yield fixture(sale, ttl=1, approved=1), None
    yield (
        fixture(["restock", MAX], ["price", MAX - 1], kind="restock", ceiling=MAX - 1),
        [3],
    )
    yield fixture(["restock", MAX], kind="restock", ceiling=MAX), [2]
    yield fixture(["restock", MAX], kind="restock", ceiling=MAX + 1), None
    yield fixture(["price", MAX + 1]), None
    yield fixture(["price", 0]), None
    yield fixture(["advance", -1], sale), None
    yield fixture(["advance", MAX - START - 600]), []
    yield fixture(["advance", MAX - START - 600], ["advance", 1]), None
    # Preserve source tokens that would round to integers in a binary float.
    for raw in ("700000.00000000001", "700000.0", "7e5"):
        yield fixture(["price", "raw"]).replace('"raw"', raw), None
    yield fixture(sale, ceiling="raw").replace('"raw"', "699999.99999999999"), None
    yield fixture(sale, ttl="raw").replace('"raw"', "60.000000000000001"), None


class DecisionBoundaries(unittest.TestCase):
    def test_python(self):
        for raw, expected in vectors():
            with self.subTest(raw=raw):
                data = json.loads(raw)
                if expected is None:
                    with self.assertRaises(ValueError):
                        execute(data, data["cases"][0], revisions=True)
                else:
                    rows = execute(data, data["cases"][0], revisions=True)
                    self.assertEqual(rows, expected)

    def check_cli(self, command):
        for raw, expected in vectors():
            with self.subTest(raw=raw):
                result = subprocess.run(
                    [*command, "--revisions"],
                    cwd=ROOT,
                    input=raw,
                    text=True,
                    capture_output=True,
                    check=False,
                    timeout=10,
                )
                if expected is None:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, "")
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout), {ID: expected})

    def test_node(self):
        self.check_cli(["node", "examples/decision.cjs", "-"])

    @unittest.skipUnless(shutil.which("go"), "optional Go toolchain unavailable")
    def test_go(self):
        with TemporaryDirectory() as dest:
            binary = Path(dest) / "consumer"
            subprocess.run(
                ["go", "build", "-o", binary, "optional/go/consumer.go"],
                cwd=ROOT,
                check=True,
                timeout=120,
                env={
                    **os.environ,
                    "GOCACHE": os.environ.get("GOCACHE", str(Path(dest) / "cache")),
                    "GOPROXY": "off",
                    "GOTOOLCHAIN": "local",
                    "GOTELEMETRY": "off",
                },
            )
            self.check_cli([binary])
            suite = blind_suite()
            for revisions in (True, False):
                result = subprocess.run(
                    [binary] + (["--revisions"] if revisions else []),
                    cwd=ROOT,
                    check=True,
                    input=json.dumps(without_answers(suite)),
                    text=True,
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(
                    check(suite, json.loads(result.stdout), revisions=revisions), []
                )
