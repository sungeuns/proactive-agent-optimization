"""Independent boundary checks for paired, offline LotWake timing estimates."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_lotwake_timing as study


class TimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = study.OUT.read_bytes()
        cls.doc = json.loads(cls.raw)
        cls.case = next(r.copy() for r in cls.doc["rows"] if r["marker"])
        cls.case.update(publishUs=140000, wakeToPixelUs=200000)

    def evaluate(self, arrival_ms, **opts):
        return study.evaluate(
            [self.case],
            {self.case["mode"]: 200000},
            patterns={"one": (arrival_ms, 0)},
            extras=(0,),
            **opts,
        )

    def test_data_only_rebuild_and_training_folds(self):
        self.assertEqual(study.encode(), self.raw)
        src = json.loads(self.raw)
        self.assertEqual(len(src["rows"]), 72)
        for name, bound in src["settings"]["guardUs"].items():
            self.assertEqual(
                bound,
                max(
                    r["wakeToPixelUs"]
                    for r in src["rows"]
                    if r["marker"] and r["mode"] != name
                ),
            )
        self.assertEqual(
            src["observed"]["byRequestedDelay"], {"0": 10, "360": 10, "850": 0}
        )
        self.assertEqual(src["observed"]["false"], 0)
        self.assertEqual(src["observed"]["eligible"], 42)
        self.assertEqual(src["observed"]["markers"], 30)

    def test_no_credit_at_exact_dwell_or_expiry(self):
        self.assertTrue(study.timely(539999, 200000, 1240000))
        self.assertFalse(study.timely(540000, 200000, 1240000))
        self.assertEqual(self.evaluate(399, pad=0)["visible500"], 1)
        self.assertEqual(self.evaluate(400, pad=0)["lookups"], 0)
        self.assertEqual(self.evaluate(400)["short"], 1)
        self.assertEqual(self.evaluate(900)["latePixelRisk"], 1)
        self.assertEqual(self.evaluate(1100)["lookups"], 0)
        self.assertEqual(self.evaluate(1100, known=False)["latePixelRisk"], 1)
        self.assertEqual(self.evaluate(2860, known=False)["lookups"], 0)

    def test_duplicate_signal_reordering_loss_and_receipt(self):
        self.assertEqual(study.arrivals((680, 70), 125), [195000, 680000])
        self.assertEqual(study.arrivals((None, None), 125), [])
        self.assertEqual(self.evaluate(None)["lostMarker"], 1)
        self.assertEqual(self.evaluate(None, spacing=125)["visible500"], 1)
        self.assertEqual(self.evaluate(680, spacing=125)["lookups"], 1)
        self.assertEqual(self.evaluate(680, spacing=125)["duplicate"], 1)
        self.assertEqual(self.evaluate(105, spacing=125, ack=20)["sends"], 2)
        self.assertEqual(self.evaluate(104, spacing=125, ack=20)["sends"], 1)

    def test_hint_depends_only_on_own_menu_and_quantity(self):
        base = {
            "current": {"seq": 1, "menu": {"units": [96000, 96000], "allowed": ["21"]}}
        }
        packet = deepcopy(base)
        packet["current"]["seq"] = 3
        packet["lastShort"] = [0, 2, 0, 0]
        self.assertFalse(study.hint(base, packet))
        packet["lastShort"][2] = 2
        self.assertTrue(study.hint(base, packet))
        packet["current"]["menu"]["units"][1] += 1
        self.assertFalse(study.hint(base, packet))
        packet["current"]["menu"]["allowed"] = None
        self.assertFalse(study.hint(base, packet))

    def test_exposure_and_callback_costs_are_distinct(self):
        paired = self.doc["paired"]
        for v in paired.values():
            self.assertEqual(v["scenes"], 72 * 11 * 3)
            self.assertEqual(v["markers"], 990)
            self.assertEqual(v["eligible"], 1386)
            self.assertEqual(
                v["lookups"],
                sum(
                    v[k]
                    for k in [
                        "irrelevantLookup",
                        "short",
                        "latePixelRisk",
                        "visible500",
                    ]
                ),
            )
        base, local = paired["closeOnly"], paired["local"]
        self.assertEqual(base["callbacks"], local["callbacks"])
        self.assertEqual(base["visible500"], local["visible500"])
        self.assertEqual(base["lookups"] - local["lookups"], base["irrelevantLookup"])
        again, receipt = paired["repeat"], paired["receipt"]
        self.assertEqual(receipt["visible500"], again["visible500"])
        self.assertLess(receipt["duplicate"], again["duplicate"])
        self.assertGreater(receipt["short"], 0)
        self.assertEqual(paired["stress"]["short"], 0)
        self.assertLess(paired["stress"]["visible500"], again["visible500"])
        self.assertEqual(self.doc["breakdown"]["offline"]["callbacks"], 0)
        self.assertEqual(len(self.doc["breakdown"]), 11)
        for field, count in again.items():
            self.assertEqual(
                count, sum(r[field] for r in self.doc["breakdown"].values())
            )
