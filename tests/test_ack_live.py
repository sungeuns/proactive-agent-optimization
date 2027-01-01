"""Regrade both stores, including failures after acknowledged storage."""

import json
import unittest
from copy import deepcopy

from optional import ack_check, ack_live


class HandoffEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trials = [json.loads(ack_live.path(i).read_bytes()) for i in (False, True)]

    def test_store_and_screen_are_different(self):
        for n, data in enumerate(self.trials):
            rows = ack_check.verify(data, n)["agents"]
            self.assertEqual(len(rows), 12)
            for name, r in rows.items():
                self.assertLessEqual(r["carts"], 4)
                self.assertEqual(r["requests"], 3 * r["carts"])
                self.assertLessEqual(r["max_gap"], 100)
                self.assertEqual(r["reply_bytes"], 46 * r["replies"])
                self.assertEqual(
                    r["hits"],
                    1 if name in ("once_loss", "stalled", "outage", "notice") else 2,
                )
            self.assertEqual(rows["stalled"]["replies"], rows["resume"]["replies"])
            self.assertEqual(rows["resume"]["bytes"], rows["stalled"]["bytes"])
            self.assertEqual(rows["blind_loss"]["bytes"], 1875)
            self.assertEqual(rows["retry"]["bytes"], 1462)
            self.assertEqual(rows["reply"]["carts"], rows["clean"]["carts"])
            self.assertEqual(rows["reply"]["replies"], 6)
            self.assertEqual(rows["retry"]["sent"], rows["notice"]["sent"])
            self.assertEqual(rows["two"]["sent"], 9)

    def test_reject_inconsistent_receipt_and_counterfactual_crash(self):
        for field in (
            "wrong",
            "extra",
            "missing",
            "timing",
            "lost",
            "tag",
            "total",
            "read",
            "settled",
            "stalled",
            "latency",
            "device",
            "budget",
            "cart",
        ):
            data = deepcopy(self.trials[0])
            arms = data["lanes"]
            wire = arms["retry"]["wire"]
            hit = wire[2]
            if field == "wrong":
                hit["receipt"]["stored"] = "0" * 32
            elif field == "extra":
                hit["receipt"]["limit"] = 100000
            elif field == "missing":
                wire.pop(1)
            elif field == "timing":
                hit["sent"] = wire[1]["sent"] + 1999
            elif field == "lost":
                wire[1]["stored"] = wire[1]["sent"]
            elif field == "tag":
                wire[1]["packet"]["tag"] = "0" * 32
            elif field == "total":
                arms["notice"]["wire"][0]["packet"]["event"]["total"] = 103300
            elif field == "read":
                arms["retry"]["ticks"][2]["message"]["ready"] += 1
            elif field == "settled":
                lost = arms["reply"]["wire"][1]
                lost["settled"] = lost["stored"]
            elif field == "stalled":
                arms["stalled"]["wire"][2]["pull"] = arms["stalled"]["wire"][2][
                    "stored"
                ]
            elif field == "latency":
                arms["resume"]["wire"][2]["pull"] -= 2000
            elif field == "device":
                data["screens"][8] = data["screens"][7]
            elif field == "budget":
                data["settings"]["attempts"] = 4
            else:
                arms["retry"]["ticks"][2]["reply"]["traffic"].pop()
            with self.subTest(field=field), self.assertRaises(ValueError):
                ack_check.verify(data, False)
