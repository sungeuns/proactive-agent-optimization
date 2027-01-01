"""Reconcile both shops and challenge the semantic checks before the file pin."""

import sys
import unittest
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from optional import lantern_board as v


class BoardReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shops = {name: v.load(name) for name in v.m.WRITERS}

    @contextmanager
    def invalid(self, writer="woo"):
        doc = deepcopy(self.shops[writer])
        yield doc
        # Bypass the file digest here to test the actual experiment invariants.
        with self.assertRaises((ValueError, RuntimeError)):
            v.validate(writer, doc)

    def test_published_observations(self):
        for writer, requests, early_total in (("woo", 207, 9), ("post", 167, 11)):
            doc = self.shops[writer]
            report = v.check(writer, doc)
            self.assertEqual((doc["requests"], doc["orders"]), (requests, 0))
            self.assertEqual(sum(x["unknown"] for x in report.values()), 1)
            rows = doc["rows"]
            quick = v.totals(rows[:12])
            later = v.totals(rows[12:15])
            self.assertEqual(
                [quick[k]["success"] for k in v.m.LANES],
                [12, 12, early_total, early_total],
            )
            self.assertTrue(
                all(t["success"] == t["reads"] == 3 for t in later.values())
            )
            self.assertTrue(all(t["reads"] == 12 for t in quick.values()))
            large = v.totals([r for r in rows[:12] if r["case"]["n"] == 442])
            page, item = large["page-plain"], large["item-plain"]
            self.assertEqual((page["saves"], item["saves"]), (3, 1326))
            self.assertEqual(
                (page["success"], item["success"]), (3, 1 if writer == "woo" else 2)
            )
            self.assertGreater(page["bytes"], item["bytes"])
            self.assertEqual(page["sql"], 51)
            self.assertEqual(item["sql"], 45090 if writer == "woo" else 11937)

    def test_controls(self):
        omitted, denied, shipping, revoked = self.shops["woo"]["rows"][15:]
        self.assertEqual(
            [v.totals([omitted])[k]["success"] for k in v.m.LANES], [0, 0, 1, 1]
        )
        for row in (denied, shipping):
            self.assertTrue(
                all(
                    t["carts"] == 1 and t["sends"] == 0
                    for t in v.totals([row]).values()
                )
            )
        self.assertTrue(
            all(
                t["reads"] == t["carts"] == t["sends"] == 0
                for t in v.totals([revoked]).values()
            )
        )

    def test_pins_and_provenance(self):
        with self.invalid() as d:
            d["sources"][v.m.PLAN] = "0" * 64
        with self.invalid() as d:
            d["orders"] = 1
        with self.invalid("post") as d:
            d["requests"] -= 1
        with self.invalid() as d:
            d["setup"]["ids"].reverse()
        with self.invalid() as d:
            d["rows"][1]["issue"]["code"] = d["rows"][0]["issue"]["code"]
        # A plausible but altered byte counter requires the pinned record.
        changed = deepcopy(self.shops["post"])
        changed["rows"][0]["reads"]["page"]["wire"] += 1
        with self.assertRaisesRegex(RuntimeError, "Changed evidence"):
            v.check("post", changed)

    def test_empty_binding_and_cadence(self):
        with self.invalid() as d:
            d["rows"][0]["initial"]["item"]["data"]["short_description"] = "old"
        with self.invalid() as d:
            d["rows"][0]["initial"]["page"]["data"]["content"]["protected"] = True
        with self.invalid("post") as d:
            d["rows"][1]["source"]["slug"] = "new"
        with self.invalid() as d:
            d["rows"][0]["reads"]["page"]["path"] += "&sku=BEAM-17"
        with self.invalid() as d:
            d["rows"][1]["case"]["first"] = "item"
        with self.invalid() as d:
            d["rows"][0]["reads"]["item"]["start"] -= 10
        with self.invalid() as d:
            d["rows"][0]["lanes"]["item-plain"]["at"] -= 10
        with self.invalid() as d:
            d["rows"][-1]["reads"] = d["rows"][0]["reads"]

    def test_publisher_and_membership(self):
        with self.invalid() as d:
            d["rows"][0]["issue"]["end"] += 1
        with self.invalid() as d:
            d["rows"][0]["when"] += 100
        with self.invalid("post") as d:
            d["rows"][3]["edits"]["items"]["commits"].pop()
        with self.invalid() as d:
            d["rows"][2]["edits"]["items"]["commits"].reverse()
        with self.invalid() as d:
            d["rows"][0]["edits"]["page"]["us"] += 10000
        with self.invalid() as d:
            d["rows"][2]["issue"]["targets"].pop()
        with self.invalid() as d:
            # A late product cannot be copied back into the early read.
            row = d["rows"][7]
            row["reads"]["item"]["data"] = row["after"]["item"]["data"]
        with self.invalid() as d:
            d["rows"][0]["reads"]["item"]["data"]["short_description"] = ""

    def test_html_pair_and_lanes(self):
        with self.invalid() as d:
            row = d["rows"][0]
            row["opposite"]["data"] = row["after"]["page"]["data"]
        with self.invalid() as d:
            body = d["rows"][3]["after"]["page"]["data"]["content"]
            body["rendered"] = body["rendered"].replace("TEA-442", "TEA-777")
        with self.invalid() as d:
            d["rows"][0]["reads"]["page"]["data"]["content"]["rendered"] += "extra"
        with self.invalid() as d:
            d["rows"][0]["lanes"].pop("item-marked")
        with self.invalid("post") as d:
            d["rows"][0]["lanes"]["page-plain"]["choice"]["end"] += 1
        with self.invalid() as d:
            row = d["rows"][15]
            row["lanes"]["page-plain"]["choice"] = row["lanes"]["item-plain"]["choice"]

    def test_guest_and_screen(self):
        with self.invalid() as d:
            d["rows"][17]["truth"]["total"] = 94200
        with self.invalid() as d:
            d["rows"][16]["quote"]["http"][-1] = 200
        with self.invalid() as d:
            d["rows"][0]["quote"]["code"] = "FAKE0000"
        with self.invalid() as d:
            d["rows"][0]["quote"]["total"] += 1
        with self.invalid() as d:
            d["rows"][0]["quote"] = None
        with self.invalid() as d:
            d["rows"][0]["lanes"]["item-plain"]["send"] -= 10
        with self.invalid() as d:
            d["rows"][17]["lanes"]["page-plain"]["send"] = d["rows"][17]["quote"][
                "finish"
            ]
        with self.invalid("post") as d:
            d["rows"][0]["lanes"]["page-plain"]["ms"] = 4000
        with self.invalid() as d:
            d["rows"][-1]["lanes"]["page-marked"]["different"] = True


if __name__ == "__main__":
    unittest.main()
