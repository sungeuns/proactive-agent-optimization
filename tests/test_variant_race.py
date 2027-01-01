import json
import unittest
from pathlib import Path

from optional import variant_race as v


class VariantRace(unittest.TestCase):
    def test_recorded_samples(self):
        data = json.loads(
            (
                Path(__file__).resolve().parents[1] / "results/variant-race.json"
            ).read_bytes()
        )
        self.assertEqual(data["independent_receipts"], list(v.COUNTS))
        self.assertEqual(len(data["boundaries"]), len(v.COUNTS))
        self.assertTrue(all(all(r.values()) for r in data["boundaries"]))
        cases = [
            (n, p, s) for n in v.COUNTS for p in v.PREFERENCES for s in v.SCENARIOS
        ]
        for record, (n, p, s) in zip(data["trials"], cases, strict=True):
            self.assertEqual(
                (record["size"], record["preference"], record["scenario"]), (n, p, s)
            )
            self.assertEqual(record["spawn"], n == 100)
            outcomes = record["outcomes"]
            self.assertEqual(
                sum(outcomes.values()), 1 if s == "batch" else n + (s == "race_revoke")
            )
            if record["sku"] is None:
                self.assertIn(s, ("race_revoke", "revoked"))
                self.assertEqual(outcomes["revoked"], n)
                self.assertNotIn("recorded", outcomes)
                continue
            self.assertEqual(outcomes["recorded"], 1)
            self.assertEqual(outcomes.get("complete", 0), 0 if s == "batch" else n - 1)
            _, _, quotes = v.family(n, p)
            self.assertEqual(record["ideal"], quotes[-1 if p == "total" else 0]["sku"])
            self.assertIn(
                (record["sku"], record["total"]),
                [(q["sku"], q["total"]) for q in quotes],
            )
            self.assertEqual(record["miss"], record["sku"] != record["ideal"])
            if s != "race_parts":
                self.assertEqual(record["miss"], s == "serial_parts")

    def test_batch_and_race(self):
        for p in v.PREFERENCES:
            self.assertFalse(v.trial(10, p, "batch")["miss"])
            self.assertFalse(v.trial(10, p, "race_batch")["miss"])
            self.assertTrue(v.trial(10, p, "serial_parts")["miss"])
            self.assertEqual(
                v.trial(10, p, "race_parts")["outcomes"], {"recorded": 1, "complete": 9}
            )

    def test_withdraw_and_deadline(self):
        self.assertTrue(all(v.boundary(10).values()))
        self.assertEqual(v.independent(10), 10)
        self.assertEqual(v.trial(10, "total", "revoked")["outcomes"], {"revoked": 10})
        outcomes = v.trial(10, "priority", "race_revoke")["outcomes"]
        self.assertIn(
            outcomes,
            [
                {"cancelled": 1, "revoked": 10},
                {"recorded": 1, "complete": 9, "too_late": 1},
            ],
        )
