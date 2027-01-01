"""Compare the offline FirstBasket model against the Python agent."""

import json
import subprocess
import unittest
from itertools import combinations, product
from pathlib import Path

from tools import offerwatch_renew_firstbasket_cli as cli

ROOT = Path(__file__).resolve().parents[1]


def browser(flag):
    return subprocess.check_output(
        ["node", "tests/renew-firstbasket-browser.cjs", flag], cwd=ROOT, timeout=30
    )


class FirstBasketUI(unittest.TestCase):
    def test_sample_matches_cli_and_public_file(self):
        raw = browser("--sample")
        self.assertEqual(raw, cli.relay.encode(cli.demo()))
        self.assertEqual(
            raw, (ROOT / "examples/renew-firstbasket/board.json").read_bytes()
        )

    def test_all_browser_decisions(self):
        doc = cli.demo()
        returned_at = doc["frames"][-1][1]
        # Check coverage separately so repeated rows cannot mask missing cases.
        skus = tuple(f"ITEM-{i}" for i in range(10))
        groups = set(combinations(skus, 2))
        groups.add(skus[6:9])
        groups.update(skus[:size] for size in range(3, 11))
        remaining = set(
            product(
                groups,
                (1, 109999, 110000, 110001, 10999999999),
                (0, 89, 90),
                cli.relay.INTENT,
                range(1, 5),
            )
        )
        lines = browser("--cases").splitlines()
        self.assertEqual(len(lines), 9720)
        for line in lines:
            names, limit, delay, intent, register, reason = json.loads(line)
            key = (tuple(names), limit, delay, intent, register)
            if key not in remaining:
                self.fail(f"Unexpected or duplicate case {line!r}")
            remaining.remove(key)
            decision = cli.relay.evaluate(
                doc, names, register, limit, intent, returned_at + delay
            )
            self.assertEqual(decision["reason"], reason, line)
        self.assertFalse(remaining)
