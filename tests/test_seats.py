"""Two-seat watch invariants and counterexamples to carrying only a scalar quote."""

import json
import tempfile
import unittest
from pathlib import Path

from experiments import seats


class SeatWatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_data = seats.generate()
        cls.histories = cls.run_data["histories"]

    def test_stored_measurements(self):
        self.assertEqual(
            self.run_data, json.loads(seats.REPORT.read_text(encoding="utf8"))
        )
        self.assertEqual(len(self.histories), 29)
        self.assertEqual(
            sum(x["receipt"] is not None for x in self.histories.values()), 7
        )
        for history in self.histories.values():
            self.assertEqual(history["receipt"], history["expected"])

    def test_exhaustive_map_counts(self):
        for name, positive in (("flat", 3471), ("tiered", 2496)):
            panel = self.run_data["maps"][name]
            self.assertEqual(panel["maps"], 4096)
            self.assertEqual(panel["eligible"], positive)
            for counts in panel["policies"].values():
                self.assertEqual(counts["valid"] + counts["missed"], positive)
                self.assertEqual(
                    sum(
                        counts[k]
                        for k in ("valid", "wrong_pair", "impossible", "quiet")
                    ),
                    4096,
                )
            self.assertEqual(panel["policies"]["map"]["valid"], positive)
            self.assertEqual(panel["policies"]["map"]["quiet"], 4096 - positive)
            self.assertGreater(panel["policies"]["count"]["impossible"], 0)
            self.assertGreater(panel["policies"]["count"]["wrong_pair"], 0)

    def test_physical_topology_and_group_charge(self):
        self.assertEqual(seats.choose(seats.Map()), (120000, "A1", "A3"))
        self.assertEqual(
            seats.choose(seats.Map(free=seats.SEATS, prices=seats.TIERED)),
            (105000, "B1", "B3"),
        )
        self.assertEqual(
            seats.choose(seats.Map(free=("B4", "B2"), order_fee=0)),
            (118000, "B2", "B4"),
        )
        for pair in (
            ("A1", "A1"),
            ("A1", "A2"),
            ("A1", "A5"),
            ("A1", "B3"),
            ("A1", "A7"),
        ):
            self.assertIsNone(seats.choose(seats.Map(free=pair)))
        for fee in (None, True, -1, 12.5, 2**53 - 1):
            self.assertIsNone(seats.choose(seats.Map(order_fee=fee)))

    def test_replay_and_second_chance(self):
        cases = self.histories
        for k in ("direct_first", "peer_first"):
            self.assertEqual(cases[k]["receipt"], cases["exact_budget"]["receipt"])
            self.assertEqual(cases[k]["reads"], 1)
            self.assertEqual(cases[k]["decisions"].count("recorded"), 1)
        self.assertIsNone(cases["peer_only"]["publisher_only"]["receipt"])
        self.assertEqual(cases["peer_only"]["receipt"]["pair"], ["A1", "A3"])
        self.assertEqual(cases["late_reopening"]["receipt"]["pair"], ["B2", "B4"])
        self.assertEqual(
            cases["replica_catches_up"]["decisions"], ["behind", "recorded"]
        )
        self.assertEqual(cases["superseded_hint"]["receipt"]["version"], 4)
        for k in (
            "no_signal",
            "untrusted_peer",
            "no_permission",
            "withdrawn",
            "hint_too_old",
        ):
            self.assertEqual(cases[k]["reads"], 0)
        for k in ("watch_boundary", "withdraw_during_read"):
            self.assertEqual(cases[k]["decisions"][0], "inactive")
        self.assertEqual(cases["expired_quote"]["decisions"], ["ineligible"])

    def test_stale_references_blocked_even_after_reopening_database(self):
        for k in ("lag_then_stale_peer", "sold_out_then_stale_peer"):
            h = self.histories[k]
            self.assertEqual(h["without_revision_floor"]["receipt"]["version"], 2)
            self.assertIsNone(h["receipt"])
            self.assertEqual(h["decisions"][-1], "behind")

    def test_untrusted_high_revision_cannot_block_valid_change(self):
        with tempfile.TemporaryDirectory() as directory:
            h = seats.replay(
                None,
                [seats.Arrival(via="unknown", hint=999), seats.Arrival(at=13)],
                Path(directory),
            )
        self.assertEqual(h["decisions"], ["route", "recorded"])
        self.assertEqual(h["receipt"]["version"], 2)
