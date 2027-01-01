"""Check that the extra-month comparison keeps the previous denominator and costs."""

import hashlib
import json
import unittest
from collections import Counter

from optional import notice_summer as q


class NoticeSummer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(q.FILE.read_bytes())

    def test_freeze_periods(self):
        self.assertEqual(
            hashlib.sha256(q.FILE.read_bytes()).hexdigest(),
            "5805323911ad9adf88ead6c0d56684c25bef3c9911c05114fb7000cfb018a444",
        )
        raw = self.report["months"]
        self.assertEqual(set(raw), {"2026-06", "2026-07", "2026-08"})
        self.assertFalse(set(raw).intersection(q.h.PINS))
        self.assertEqual(self.report, q.packet(raw))

    def test_independent_cost_and_loss(self):
        raw = self.report["months"]
        for key, group in self.report["scores"].items():
            periods = list(raw.values()) if key == "all" else [raw[key]]
            pub = sum(p["events"]["items"] for p in periods)
            for kind, row in group.items():
                c = Counter()
                for p in periods:
                    c.update(p["panels"][kind]["all"])
                self.assertEqual(row["n"], c["valid"] + c["unknown"] + c["wrong"])
                self.assertEqual(c["wrong"], c["price_changed"] + c["rerank_only"])
                self.assertEqual(row["n"] % 6, 0)
                for i, s in enumerate(("shop", "higher")):
                    bad = c[s + "_wrong"]
                    self.assertEqual(bad, c["wrong"])
                    self.assertEqual(row["raw"][i], c[s + "_raw"])
                    self.assertEqual(
                        row["batch"][i], bad + c[s + "_unknown"] + c[s + "_valid"]
                    )
                    self.assertEqual(row["lost"][i], c[s + "_valid"])
                    for x in (0, 1):
                        self.assertAlmostEqual(
                            6 * row["cost"][x][i],
                            6 * pub + 16 * (c[s + "_raw"] + x * c["n"]),
                        )

    def test_sixteen_devices_does_not_transfer(self):
        first = json.loads(q.h.RESULT.read_bytes())
        first = {k: v for k, v in first.items() if k.startswith("20")}
        extra = self.report["months"]
        merged = first | extra
        initial = q.summary(first, list(first), "triple10")
        self.assertGreater(initial["cost"][0][0], 10 * initial["cost"][0][1])
        for data in [extra, merged, *({m: extra[m]} for m in extra)]:
            score = q.summary(data, list(data), "triple10")
            self.assertGreater(score["lost"][0], 10 * score["lost"][1])
            self.assertLess(score["cost"][0][0], 10 * score["cost"][0][1])
            self.assertLess(score["batch"][0], 3 * score["batch"][1])
        self.assertEqual(q.summary(merged, list(merged), "triple10")["n"], 914886)
