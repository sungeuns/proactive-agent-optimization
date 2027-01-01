import json
import unittest

from optional import catch_renew_bridge_data as trial


class PublicHistory(unittest.TestCase):
    def test_enumerated_query_times(self):
        for held in (1, 2, 10, 59, 60, 61, 100, 120, 121, 179, 180, 365):
            for span in (1, 10, 11, 12, 13, 69, 70, 71, 72, 120, 121, None):
                for p in (10, 30, 60, 90, 180):
                    with self.subTest(p=p, held=held, span=span):
                        results = [0, 0, 0, 0]
                        for phase in range(p):
                            before = list(range(phase - p * 2, 1, p))
                            following = phase or p
                            if span is not None and following + 10 >= span:
                                results[3] += 1
                                continue
                            results[2] += 1
                            for i in range(2):
                                results[i] += before[-1 - i] > -held
                        self.assertEqual(tuple(results), trial.phases(held, span, p))

    def test_boundaries(self):
        self.assertEqual(trial.phases(30, 11, 30), (0, 0, 0, 30))
        self.assertEqual(trial.phases(30, 12, 30), (1, 0, 1, 29))
        self.assertEqual(trial.phases(30, 41, 30), (30, 0, 30, 0))
        self.assertEqual(trial.phases(59, None, 30), (30, 29, 30, 0))
        self.assertEqual(trial.phases(60, None, 30), (30, 30, 30, 0))
        self.assertEqual(trial.phases(29, None, 30), (29, 0, 30, 0))

    def test_frozen_annual_inputs(self):
        raw = trial.OUT.read_bytes()
        self.assertEqual(trial.PIN, trial.digest(raw))
        x = json.loads(raw)
        trial.validate(x)
        self.assertEqual(sum(s["counts"]["first"] for s in x["years"].values()), 105472)
        self.assertEqual(x["total"][2]["history"] - x["total"][2]["current"], 637366)
        self.assertEqual(x["total"][4]["helpedAtLeastOnce"], 3451)
        x["total"][0]["current"] -= 1
        with self.assertRaises(ValueError):
            trial.validate(x)
