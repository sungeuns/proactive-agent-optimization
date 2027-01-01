"""Cross-check frozen study comparisons and reject invalid event or clock records."""

import io
import unittest
import zipfile
from copy import deepcopy

from optional import catch_renew_dropgate as base
from optional import catch_renew_dropgate_kit as kit
from optional import catch_renew_dropgate_repeat as replay
from optional import catch_renew_dropgate_rescue as rescue


class StudyTest(unittest.TestCase):
    def test_consistent_costs(self):
        for lab, ns, ok in [
            (base, (72860, 111952, 2670), "pause"),
            (rescue, (74321, 114053, 1648), "hint"),
            (replay, (74930, 115065, 1805), "stamp"),
        ]:
            c = lab.report(lab.frozen())
            if lab is replay:
                c = c["metrics"]
            self.assertEqual(sum(v["requests"] for v in c.values()), ns[-1])
            self.assertEqual(c[ok]["wrong"], 0)
            for s in c.values():
                self.assertEqual((s["eligible"], s["sampled"]), ns[:2])
                self.assertEqual(
                    s["eligible"], s["correct"] + s["priceError"] + s["hidden"]
                )
                self.assertEqual(s["wrong"], s["invalid"] + s["priceError"])
                self.assertEqual(
                    s["sampled"], s["eligible"] + s["quiet"] + s["invalid"]
                )

    def test_boundary(self):
        self.assertIsNone(
            base.available({"stock": 0, "price": 105000, "fee": 0}, 110000)
        )
        for fee, value in [(5000, 110000), (5001, None)]:
            self.assertEqual(
                base.available({"stock": 1, "price": 105000, "fee": fee}, 110000), value
            )
        s = base.frozen()["runs"][0]
        with self.assertRaises(ValueError):
            list(base.intervals(s, 0))
        self.assertLess(
            base.metrics(s, 1)["pause"]["sampled"], base.metrics(s)["pause"]["sampled"]
        )

    def test_rescue_clocks(self):
        r = rescue.frozen()["runs"][0]
        for field, change in (("attempt", 3), ("at", r["ready"]), ("mode", "clean")):
            sample = deepcopy(r)
            row = next(
                h for h in sample["heads"] if h["mode"] == "hint" and h["attempt"] == 0
            )
            row[field] = change
            with self.assertRaises(ValueError):
                rescue.schedule(sample)

    def test_repeat_clocks(self):
        r = replay.frozen()["runs"][0]
        for field, change in (
            ("bytes", 0),
            ("compact", 0),
            ("at", r["ready"]),
            ("version", 2),
        ):
            sample = deepcopy(r)
            sample["copies"][0][field] = change
            with self.assertRaises(ValueError):
                replay.channel(sample)

    def test_raw_and_payload(self):
        r = replay.report(replay.frozen())
        self.assertEqual(r["bytes"]["repeat"], 60348)
        self.assertEqual(r["bytes"]["repeatCompact"], 19740)
        m = r["metrics"]
        self.assertEqual((m["poll"]["heads"], m["stamp"]["heads"]), (592, 48))
        self.assertEqual(m["stamp"]["correct"] - m["poll"]["correct"], 2202)
        self.assertEqual(m["outage"]["wrong"], 5733)
        rolls = rescue.report(rescue.frozen())
        self.assertEqual(rolls["hint"]["correct"] - rolls["fixed"]["correct"], 1859)
        self.assertEqual(rolls["backup"]["wrong"], 796)

    def test_kit(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            self.assertEqual(len(z.namelist()), 5)
            self.assertIsNone(z.testzip())
            for name, data in kit.files().items():
                self.assertEqual(z.read(name), data)
            self.assertNotIn(b"../docs/", z.read("README.ko.md"))
