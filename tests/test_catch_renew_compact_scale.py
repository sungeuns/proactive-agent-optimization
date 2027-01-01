"""Check observed trip counts, reconstructed framing and deliberate adverse cases."""

import unittest
from collections import defaultdict
from copy import deepcopy

from optional import catch_renew_compact_scale as m


class TestCompactScale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary = m.check()
        cls.raw = m.observed()

    def test_priced_updates(self):
        for size, arms in self.summary["groups"].items():
            with self.subTest(size=size):
                self.assertEqual(arms["single"]["originRequests"], 16)
                for k, v in arms["single"]["methods"].items():
                    self.assertEqual(v["frames"], 64)
                    self.assertEqual(v["matched"], 64)
                    count = 64 if size != "1" and k.startswith("compact") else 0
                    self.assertEqual(v["deltas"], count)
                for v in arms["all"]["methods"].values():
                    self.assertEqual(v["deltas"], 0)
                for v in arms["session"]["methods"].values():
                    self.assertEqual(v["matched"], 128)

    def test_counterexamples(self):
        g = self.summary["groups"]

        def r(n, stage, key):
            return g[str(n)][stage]["methods"][key]["clientResponse"]

        self.assertLess(r(100, "single", "full.gz"), r(100, "single", "compact"))
        self.assertLess(r(1, "single", "full.gz"), r(1, "single", "compact.gz"))
        self.assertLess(r(1000, "session", "full.gz"), r(1000, "session", "compact"))
        self.assertGreater(
            r(1000, "single", "full.gz"), 100 * r(1000, "single", "compact")
        )
        self.assertLess(
            r(1000, "initialAndSparse", "full"),
            10 * r(1000, "initialAndSparse", "compact"),
        )

    def test_gap(self):
        g = self.summary["groups"]["100"]
        self.assertEqual(g["idle"]["originRequests"], 0)
        self.assertEqual(g["repair"]["directRecoveryReads"], 4)
        self.assertEqual(g["repair"]["originRequests"], 6)
        for k in m.model.METHODS:
            self.assertEqual(g["drop"]["methods"][k]["dropped"], 2)
            self.assertEqual(
                g["next"]["methods"][k]["gaps"], 2 if k.startswith("compact") else 0
            )
            self.assertEqual(g["return"]["methods"][k]["matched"], 2)
            self.assertEqual(g["confirm"]["methods"][k]["matched"], 8)
        self.assertEqual(sum(v["matched"] for v in g["repair"]["methods"].values()), 4)

    def test_width(self):
        x = self.summary["counterfactual"]
        self.assertGreater(x["400-wide"]["full.gz"], 10 * x["400"]["full.gz"])
        self.assertGreater(x["472"]["full.gz"], 10 * x["471"]["full.gz"])
        self.assertEqual(x["472"]["compact"], x["471"]["compact"])

    def test_corrupt_packets_even_without_pin(self):
        for field in [
            "raw",
            "body",
            "crc",
            "response",
            "header",
            "wallUs",
            "seq",
            "at",
            "decodeNs",
            "lagUs",
        ]:
            with self.subTest(field=field):
                sample = deepcopy(self.raw["trials"][1])
                sample["steps"][1]["clients"][3][field] = True
                with self.assertRaises(ValueError):
                    m.validate_trial(
                        sample, 100, False, self.raw["since"], defaultdict(list)
                    )
        for stage, key in [
            (17, "clients"),
            (18, "hubHeaders"),
            (21, "direct"),
            (21, "origin"),
        ]:
            with self.subTest(stage=stage, key=key):
                sample = deepcopy(self.raw["trials"][1])
                sample["steps"][stage][key].pop()
                with self.assertRaises(ValueError):
                    m.validate_trial(
                        sample, 100, False, self.raw["since"], defaultdict(list)
                    )

    def test_chunk_sizes(self):
        self.assertEqual(m.chunk(15), 20)
        self.assertEqual(m.chunk(16), 22)
        self.assertEqual(m.quantile([0] * 19 + [1], 95), 0)
