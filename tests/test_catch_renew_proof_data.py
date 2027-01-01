"""Independent probes for changed values, repeated confirmations and relay traffic."""

from copy import deepcopy
from itertools import product
from unittest import TestCase

from optional import catch_renew_proof_data as proof


def make(obs):
    return {t: (n, 0) for t, n in obs}


def replay(obs, other=()):
    return proof.month({"item": make(obs), "other": make((t, 0) for t in other)})


class ProofData(TestCase):
    def test_no_crossing_bad_value_or_absence(self):
        for obs in ([(0, 4), (5, None), (10, 1)], [(0, 4), (20, 1)]):
            doc = replay(obs)
            self.assertEqual(doc["starts"], 1)
            for row in doc["probe"].values():
                self.assertEqual(row["unresolved"], 1)
                self.assertEqual(row["total"], proof.zero())

    def test_simultaneous_other_update_is_excluded(self):
        obs = [(0, 4), (10, 4), (20, 0)]
        for updates, expected in (((), 0), ((20,), 0), ((10,), 1), ((5, 20), 1)):
            row = replay(obs, updates)["probe"]["2"]
            self.assertEqual(row["relay"]["unsupported"], expected)
            self.assertEqual(row["fixed"]["20"], proof.zero())
            self.assertEqual(row["fixed"]["25"]["unsupported"], 1)

    def test_target_reports_do_not_renew_own_masked_clock(self):
        obs = [(0, 4), (5, 4), (10, 3), (15, 3), (20, 4)]
        r = replay(obs)["probe"]["4"]
        self.assertEqual(r["recovered"], 1)
        self.assertEqual(r["total"]["supported"], 1)
        self.assertEqual(r["relay"], proof.zero())

    def test_repeat_count_is_new_confirmation(self):
        row = replay([(0, 7), (10, 7), (20, 7), (30, 7)])["probe"]["1"]
        self.assertEqual(row["fixed"]["20"]["supported"], 3)
        self.assertEqual(row["changed"]["supported"], 1)

    def test_direct_enumeration(self):
        times = [0, 10, 25, 30, 40]
        others = [5, 15, 20, 35]
        for counts in product((3, 4, 6, 8), repeat=5):
            probes = replay(list(zip(times, counts, strict=True)), others)["probe"]
            for lag in proof.LAGS:
                probe = probes[str(lag)]
                pairs = []
                for i in range(len(times) - lag):
                    if counts[i] < 4:
                        continue
                    end = times[i + lag]
                    last = i
                    while last and counts[last] == counts[last - 1]:
                        last -= 1
                    pairs.append(
                        (end - times[i], end - times[last], counts[i + lag] >= 4)
                    )
                self.assertEqual(probe["relay"], probe["total"])
                for key, good in (("supported", True), ("unsupported", False)):
                    subset = [(age, delta) for age, delta, ok in pairs if ok == good]
                    self.assertEqual(probe["total"][key], len(subset))
                    self.assertEqual(
                        probe["changed"][key], sum(d < 20 for _, d in subset)
                    )
                    for limit in proof.BUDGETS:
                        self.assertEqual(
                            probe["fixed"][str(limit)][key],
                            sum(a < limit for a, _ in subset),
                        )

    def test_limits_selected_from_first_month(self):
        doc = proof.read()
        period = doc["periods"]["202407"]["probe"]["2"]
        self.assertEqual(doc["minutes"], proof.choose(period))
        self.assertGreaterEqual(
            period["variable"]["supported"], period["fixed"]["20"]["supported"]
        )

    def test_reject_drift(self):
        doc = proof.read()
        for field in ("total", "relay", "variable"):
            bad = deepcopy(doc)
            row = bad["periods"]["202603"]["probe"]["2"]
            row[field]["supported"] = bad["periods"]["202603"]["starts"] + 1
            with self.assertRaises(ValueError):
                proof.validate(bad)

    def test_ties_pick_shortest_monotone_limits(self):
        self.assertEqual(proof.choose(proof.score({})), [0, 0, 0])

    def test_match_uses_exact_boundary_in_expectation(self):
        candidates = {
            4: proof.zero(),
            8: {"supported": 4, "unsupported": 1},
            10: {"supported": 10, "unsupported": 5},
        }
        match = proof.match(candidates, 7)
        self.assertEqual(
            match, {"threshold": 10, "from": 10, "take": 2, "unsupportedNumerator": 18}
        )
        with self.assertRaises(ValueError):
            proof.match(candidates, 16)

    def test_descending_quantities_include_empty_intervals(self):
        row = replay([(0, 4), (5, 2), (10, 8), (15, 4), (20, 0)])["probe"]["1"]
        ladder = proof.thresholds(row)
        self.assertEqual(ladder[9], proof.zero())
        self.assertEqual(ladder[5], {"supported": 1, "unsupported": 0})
        self.assertEqual(ladder[4], {"supported": 1, "unsupported": 2})
