"""Check causal rolling times, outcomes by phase, and boundaries between renders."""

import copy
import unittest

from optional import catch_renew_dispatch as trial
from optional import catch_renew_dispatch_kit as kit
from optional import catch_renew_dispatch_pace as pace


class Pace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = pace.verified()

    def test_delay_and_recovery(self):
        rows = trial.audit(self.d)
        for begin, end, expected in [
            (1, 9, [9] * 4),
            (10, 27, [0, 10, 0, 10]),
            (28, 36, [9, 8, 9, 8]),
        ]:
            hits = [
                sum(
                    r["screen"] is not None
                    and begin <= r["rev"] <= end
                    and r["lane"] == i
                    for r in rows
                )
                for i in range(4)
            ]
            self.assertEqual(hits, expected)

    def test_recent(self):
        for lane in range(4):
            history = []
            for e in self.d["data"]["events"]:
                for s in e["slots"]:
                    r = s["results"][lane]["host"]
                    prev = history[-3:]
                    expected = (
                        sorted(prev)[0 if len(prev) == 1 else 1]
                        if prev and lane % 2
                        else 0
                    )
                    self.assertEqual(r["guard"], expected)
                    if "received" in r:
                        history.append(r["received"] - r["loaded"])
        doc = copy.deepcopy(self.d)
        doc["data"]["events"][4]["slots"][1]["results"][1]["host"]["guard"] += 1
        with self.assertRaises(ValueError):
            trial.audit(doc)

    def test_one_uncertain_transition(self):
        unknown = [
            (e["case"], i, t)
            for e in self.d["data"]["events"]
            for i, f in enumerate(e["frames"])
            for t, k in f
            if k == "unknown"
        ]
        self.assertEqual(unknown, [("357", 2, 1402)])
        rows = trial.audit(self.d)
        a = next(r for r in rows if r["rev"] == 1 and r["lane"] == 2)
        self.assertEqual(a["screen"]["first"], 1422)
        self.assertGreaterEqual(a["screen"]["span"], 1000)
        fr = [(i * 20, "unknown" if i == 40 else "OW-A") for i in range(80)]
        self.assertFalse(trial.pixels(fr, "OW-A", 2000)["match"])
        bad = copy.deepcopy(self.d)
        bad["data"]["events"][0]["frames"][2][90][1] = "unknown"
        with self.assertRaises(ValueError):
            trial.audit(bad)

    def test_browser_payload(self):
        data = kit.payload()
        self.assertEqual(len(data["episodes"]), 33)
        choices = [
            r for e in data["episodes"] for x in e["slots"] for r in x["choices"]
        ]
        self.assertEqual(len(choices), 396)
        self.assertEqual(sum(r["ticket"] is not None for r in choices), 374)
        self.assertEqual(sum(r["screen"] is not None for r in choices), 274)
        self.assertNotIn(b"href=", kit.page(data))
