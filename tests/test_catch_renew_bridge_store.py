import json
import unittest

from optional import catch_renew_bridge as trial
from optional import catch_renew_bridge_cases as plan


class PublicShop(unittest.TestCase):
    def test_repeated_current_and_conflict(self):
        reader = plan.Reader("slow", "html")
        current = {
            "arm": "get",
            "http": 200,
            "prior": None,
            "record": [1, 1500, 105000, 1],
            "end": 5500,
        }
        new = current | {"record": [2, 3000, 100000, 1], "end": 7500}
        self.assertEqual(reader.consume(current, 1900)[0], "new")
        state, body = reader.consume(new, 3200)
        self.assertEqual(state, "new")
        self.assertEqual(plan.a.decode(body)[1], [[1500, 3000, 105000, 1]])
        self.assertEqual(reader.consume(new, 3300), ("duplicate", None))
        self.assertEqual(reader.consume(current, 3500), ("older", None))
        for conflict in (
            {"prior": [1, 1500, 109000, 1]},
            {"end": 7550},
            {"record": [2, 3000, 100300, 1]},
        ):
            with self.assertRaises(ValueError):
                reader.consume(new | conflict, 3600)

    def test_cold_reader(self):
        record = {
            "arm": "get",
            "http": 200,
            "prior": None,
            "record": [4, 4100, 100000, 1],
            "end": 9000,
        }
        before = [3, 2300, 105000, 1]
        for fmt in plan.FORMATS:
            bare = plan.Reader("slow", fmt).consume(record, 4300)
            history = plan.Reader("history", fmt).consume(
                record | {"prior": before}, 4300
            )
            self.assertEqual(plan.a.decode(bare[1])[1], [])
            self.assertEqual(plan.a.decode(history[1])[1], [[2300, 4100, 105000, 1]])
            self.assertEqual(
                plan.Reader("history", fmt).consume(record | {"prior": before}, 9000),
                ("expired", None),
            )

    def test_read_provenance(self):
        def change_tag(c):
            next(x for x in c["reads"] if x[7] == 304)[9] = ""

        def change_length(c):
            next(x for x in c["reads"] if x[7] == 200)[8] += 1

        for change in (
            change_tag,
            change_length,
            lambda c: c["reads"][0].__setitem__(3, 0),
            lambda c: c["reads"].pop(12),
            lambda c: c["reads"][4].__setitem__(1, "fast"),
            lambda c: c["final"]["publications"]["history.json"].__setitem__(0, 1),
            lambda c: c["journal"].pop(1),
            lambda c: c["journal"][1].__setitem__(0, 0),
            lambda c: c["lanes"][4]["decisions"][0].__setitem__(4, "scan"),
            lambda c: c["scan"][2].update(guard=None),
            lambda c: c["drain"][0]["ack"].__setitem__(1, "RP-01.99"),
            lambda c: c["restored"][2]["bill"].update(total=100000),
            lambda c: c["lanes"][1]["replay"].update(status="claimed"),
            lambda c: c["frames"][2][1].__setitem__(0, 0),
        ):
            shop = trial.read("first")
            change(shop["runs"][0])
            with self.assertRaises(ValueError):
                trial.audit(shop, "first")

    def test_equivalent_traffic(self):
        for mode in trial.PINS:
            rows = trial.audit(trial.read(mode), mode)
            self.assertEqual(len(rows), 250)
            for scene in plan.STEPS:
                for fmt in plan.FORMATS:
                    group = {
                        r["method"]: r
                        for r in rows
                        if r["case"] == mode + "." + scene and r["format"] == fmt
                    }
                    self.assertEqual(group["history"]["gets"], group["slow"]["gets"])
                    self.assertEqual(
                        group["history"]["bytes"], group["bridge"]["bytes"]
                    )
                    self.assertEqual(group["guard"]["posts"], group["bridge"]["posts"])
                    self.assertEqual(group["guard"]["gets"], 0)
                    self.assertTrue(
                        0 <= 10 * group["slow"]["gets"] - group["fast"]["gets"] <= 9
                    )
                    if scene == "gap_503":
                        self.assertFalse(group["fast"]["matchedPrice"])
                        self.assertFalse(group["slow"]["issued"])
                        self.assertTrue(group["history"]["issued"])
                    if scene == "full_outage":
                        self.assertFalse(any(v["issued"] for v in group.values()))

    def test_checked_evidence(self):
        csv, data = trial.payload()
        self.assertEqual(len(csv.splitlines()), 501)
        self.assertEqual(csv, trial.CSV.read_bytes())
        self.assertEqual(data, trial.OUT.read_bytes())
        x = json.loads(data)
        self.assertEqual(len(x["cases"]), 50)
        self.assertEqual(len(x["summary"]), 10)
        for counts in x["summary"].values():
            self.assertEqual(counts["outcomes"].get("wrong", 0), 0)
        for v in x["formats"].values():
            self.assertEqual(
                sum(v[k] for k in ("both", "neither", "unknown", "lost", "gained")), 40
            )
