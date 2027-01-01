"""Match merchant changes to each individual display, including missed opportunities."""

import unittest
from copy import deepcopy

from optional import lantern_flare as f


class Signals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = f.load()
        cls.result = f.check(cls.doc)

    def test_display_windows(self):
        expected = {
            "long": [3, 2, 2, 2, 2],
            "brief": [0, 0, 0, 2, 2],
            "fast": [0, 2, 2, 2, 2],
            "aligned": [3, 0, 3, 3, 3],
            "outage": [3, 0, 3, 0, 3],
            "gap": [0] * 5,
            "stale": [0] * 5,
            "revoked": [0] * 5,
            "unchanged": [0] * 5,
            "reopen": [0, 0, 0, 2, 2],
        }
        for kind, steps in expected.items():
            for fmt in ("html", "json"):
                self.assertEqual(
                    [self.result[kind][fmt + "_" + k]["display"] or 0 for k in f.PATHS],
                    steps,
                )
        self.assertEqual(self.result["revoked"]["html_poll"]["wake"], [1])
        self.assertEqual(self.result["stale"]["json_edge"]["wake"], [3])
        self.assertEqual(self.result["unchanged"]["json_edge"]["wake"], [])
        self.assertEqual(self.result["unchanged"]["html_queue"]["wake"], [1, 3, 5])

    def test_two_cycles(self):
        for data in f.compare():
            results = f.summary(data)
            for fmt in ("html", "json"):
                self.assertEqual(
                    [
                        (
                            results[fmt + "_" + key]["displays"],
                            results[fmt + "_" + key]["http"],
                        )
                        for key in f.PATHS
                    ],
                    [(3, 44), (2, 28), (4, 34), (5, 31), (6, 37)],
                )
        self.assertTrue(f.timing(self.doc)["late"])
        self.assertEqual(f.timing(f.repeat())["late"], 0)

    def test_native_counts(self):
        stats = f.timing(self.doc)
        self.assertEqual(
            [stats[k] for k in ("writes", "jobs", "expansions")], [23, 18, 10]
        )
        self.assertLess(stats["id"] * 20, stats["full"])
        self.assertEqual(self.doc["requests"], 391)
        self.assertEqual(self.doc["guests"], 60)

    def change(self, kind, step, path, value):
        doc = deepcopy(self.doc)
        item = doc["rows"][list(f.SCHEDULE).index(kind)]["rounds"][step - 1]
        *middle, final = path.split(".")
        for k in middle:
            item = item[int(k) if k.isdigit() else k]
        item[int(final) if final.isdigit() else final] = value
        with self.subTest(kind=kind, path=path), self.assertRaises(RuntimeError):
            f.check(doc)

    def test_coalesced_or_lost(self):
        self.change("brief", 3, "signal.jobs.0", 1000000)
        self.change("brief", 3, "worker.events.0.limit", None)
        self.change("fast", 2, "worker.events.0.limit", 0)
        self.change("long", 2, "worker.states.1", "failed")
        self.change("outage", 2, "worker.fails", [0, 0])
        self.change("gap", 2, "worker.after", [123, 456])
        self.change("unchanged", 3, "signal.updates.0.changed", True)
        self.change("brief", 2, "worker.events", [{}])
        self.change("fast", 2, "worker.events.0.fields", [])
        self.change("brief", 2, "probe.after.totals.3", 302700)

    def test_eligibility_and_consent(self):
        self.change("long", 2, "arms.html_edge.cart.after.lines.0.2", 1)
        self.change("long", 2, "arms.html_edge.candidate.krw", 297701)
        self.change("fast", 2, "lanes.html_edge.ms", 499)
        self.change("aligned", 3, "lanes.json_edge.send", 0)
        self.change("outage", 2, "tick.expanded", True)
        self.change("revoked", 3, "arms.json_queue_check.reads", [{}])
        self.change("revoked", 2, "tick.permitted", True)
        self.change("stale", 3, "arms.json_edge.status", "ready")
        self.change("reopen", 4, "arms.html_edge.status", "unchanged")
