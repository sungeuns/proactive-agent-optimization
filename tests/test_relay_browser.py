"""Pure-Python cross-checks for private loopback connection and quote traces."""

import hashlib
import json
import unittest

from optional.relay_browser import REPORT, audit


class RelayBrowser(unittest.TestCase):
    def test_archived_panels(self):
        raw = REPORT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "0b580d104761292d3bf9c959d4a413820e67f0fa346d7284cbc44b7c7d5c6c64",
        )
        panels = json.loads(raw)
        self.assertEqual(len(panels), 2)
        main, phase = [audit(d, bool(i)) for i, d in enumerate(panels)]

        def totals(stats):
            return [
                (s["saved"], s["eligible"], s["quote"], s["connection"])
                for s in stats.values()
            ]

        self.assertEqual(
            totals(main),
            [
                (6, 18, 44, 40),
                (8, 18, 46, 40),
                (12, 18, 46, 40),
                (14, 18, 46, 40),
                (16, 18, 50, 40),
                (16, 18, 72, 0),
                (18, 18, 100, 0),
            ],
        )
        self.assertEqual(
            totals(phase),
            [
                (16, 32, 64, 64),
                (16, 32, 72, 64),
                (25, 32, 87, 55),
                (32, 32, 104, 48),
                (12, 32, 112, 0),
                (18, 32, 134, 0),
                (26, 32, 162, 0),
                (32, 32, 182, 0),
            ],
        )

    def test_event_id_is_not_a_quote_acknowledgement(self):
        panel = json.loads(REPORT.read_bytes())[0]
        arms = panel["results"][10]["arms"]
        self.assertEqual(arms["pending"]["connections"][1]["cursor"], "2")
        self.assertEqual(arms["delta"]["browser"]["saved"], [])
        self.assertEqual(arms["pending"]["browser"]["saved"], [[802, 90000]])
        arms["pending"]["connections"][1]["cursor"] = "1"
        with self.assertRaisesRegex(ValueError, "Last-Event-ID"):
            audit(panel)

    def test_overflow_coalescing_and_scope(self):
        panel = json.loads(REPORT.read_bytes())[0]
        arms = panel["results"][7]["arms"]
        self.assertEqual(
            arms["delta"]["connections"][1]["frames"][0][2], ["shipping", "P71"]
        )
        reset = panel["results"][8]["arms"]["delta"]["connections"][1]["frames"][0]
        self.assertEqual(reset[2], ["*"])
        reset[2] = ["P74"]
        with self.assertRaisesRegex(ValueError, "Replay payload"):
            audit(panel)

    def test_quote_mutation_and_duplicate_confirmation(self):
        panel = json.loads(REPORT.read_bytes())[0]
        row = panel["results"][3]["arms"]["sync"]
        row["quotes"][-1]["body"]["shipping"] = 100
        with self.assertRaisesRegex(ValueError, "Quote mismatch"):
            audit(panel)
        row["quotes"][-1]["body"]["shipping"] = 0
        row["browser"]["saved"] *= 2
        with self.assertRaisesRegex(ValueError, "Quote decision"):
            audit(panel)

    def test_delayed_consent_and_expiry(self):
        for panel_id, index, mode in [(0, 18, "sync"), (1, 3, "one")]:
            panel = json.loads(REPORT.read_bytes())[panel_id]
            row = panel["results"][index]["arms"][mode]["browser"]
            self.assertFalse(row["saved"])
            row["saved"] = [[row["checks"][1]["done"], 90000]]
            with self.assertRaisesRegex(ValueError, "Quote decision"):
                audit(panel, bool(panel_id))

    def test_no_omitted_retries_or_false_starts(self):
        panel = json.loads(REPORT.read_bytes())[1]
        row = panel["results"][0]["arms"]["two"]["browser"]
        row["checks"].pop()
        with self.assertRaisesRegex(ValueError, "Initial check"):
            audit(panel, True)
        panel["results"].pop()
        with self.assertRaisesRegex(ValueError, "Changed trial matrix"):
            audit(panel, True)
