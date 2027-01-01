"""Compare the indexed sensitivity computation against a per-candidate replay."""

import json
import unittest
from random import Random

from optional import catch_renew_charge_stale as study
from tests.test_catch_renew_charge_data import item


class FreightRevision(unittest.TestCase):
    def test_full_recovery_reference(self):
        doc = json.loads(study.OUT.read_bytes())
        study.audit(doc)
        self.assertEqual(doc["oracleChecks"], 6597)
        for k, win in (("5", True), ("10", False)):
            row = doc["one"][k]
            self.assertEqual(
                row["discardWaste"]["max"] * 10 <= doc["oracleChecks"] - doc["hits"],
                win,
            )
            self.assertGreater(row["trustMissed"]["min"], 0)
        doc["one"]["1"]["discardWaste"]["sum"] -= 1
        with self.assertRaises(ValueError):
            study.audit(doc)

    def test_direct_replay(self):
        rng = Random(309)
        rows = []
        for _ in range(137):
            before = rng.randrange(1200)
            after = rng.randrange(1200)
            limit = rng.randrange(1200)
            w = study.data.Watch(
                ("AZ",), item(1, 2, cost=before), item(3, 4, cost=after), 10000 + limit
            )
            rows.append(study.data.Ranked(w, 0, study.data.Fraction(0)))
        for step in (100, 500):
            results = study.cells(rows, step)
            for n in study.RATES:
                stats = results[str(n)]
                outcomes = []
                for start in range(100):
                    waste = bad = lost = 0
                    for i, row in enumerate(rows):
                        stale = (i - start) % 100 < n
                        w = row.watch
                        old = w.initial.cost
                        now = w.current.cost
                        left = w.limit - 10000
                        shown = old if stale else now
                        use = shown - shown % step <= left
                        if now <= left:
                            lost += not use
                        else:
                            waste += stale or use
                            bad += use
                    outcomes.append((waste, bad, lost))
                for i, k in enumerate(("discardWaste", "trustWaste", "trustMissed")):
                    values = [r[i] for r in outcomes]
                    self.assertEqual(
                        stats[k],
                        {"min": min(values), "max": max(values), "sum": sum(values)},
                    )
