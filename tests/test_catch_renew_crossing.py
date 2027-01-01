"""Test falsifiable metrics and reconstruction from the isolated shop recordings."""

import io
import json
import unittest
import zipfile

from optional import catch_renew_crossing as lab
from optional import catch_renew_crossing_kit as kit


class Crossing(unittest.TestCase):
    def test_results(self):
        data = kit.evidence()
        all_trials, ok, lost = data["scores"]
        self.assertEqual(
            [row["correct"] for row in all_trials.values()],
            [2, 2, 1, 7, 44, 44, 44, 44],
        )
        for k, r in all_trials.items():
            self.assertEqual((r["eligible"], r["wrong"], r["late"]), (44, 0, 0))
            self.assertEqual(r["groups"], [ok[k]["correct"], lost[k]["correct"]])
            self.assertEqual(lost[k]["correct"], 22 if r["prechecked"] else 0)
        self.assertEqual(data["change"]["both"]["frames"], 11)
        self.assertEqual(data["change"]["snapshot"]["wrongFirst"], 4)
        self.assertEqual(data["outcomes"], {"win": 1, "loss": 4, "tie": 7})

    def test_seller_cost(self):
        data = kit.demand()
        self.assertEqual(data["priceRows"] + data["shift"]["priceRows"], 14977158)
        for row in data["rows"]:
            self.assertLessEqual(row["merged"], row["individual"])
            self.assertEqual(row["hits"], row["merged"])
            self.assertLessEqual(row["limited"] * 10, row["merged"] * 11)
            self.assertLessEqual(row["limitedWarm"], row["individual"])
        self.assertGreater(data["rows"][0]["possible"] / data["rows"][0]["merged"], 203)
        self.assertEqual(data["rows"][-1]["individual"], 3554456)

    def test_kit(self):
        d = kit.evidence()
        raw = kit.bundle(d)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertNotIn(b"href=", z.read("실습.html"))
            self.assertEqual(
                z.read("receipts.csv"), kit.source(kit.EX + "receipts.csv")
            )
            self.assertEqual(z.read("OfferWatch-CartChecks.pyz"), kit.roster.guarded())
            self.assertEqual(z.read("try.cjs"), kit.source(kit.EX + "try.cjs"))
        self.assertEqual(kit.WEB.read_bytes(), kit.screen(d, raw))

    def bad(self, fn):
        d = json.loads(lab.PATH.read_bytes())
        g = d["runs"][0]["worlds"]["plain"]["groups"]["04524"]
        rows = {r["method"]: r for r in g["records"]}
        fn(g, rows)
        with self.assertRaises(ValueError):
            lab.validate(d)

    def test_tamper(self):
        self.bad(lambda g, r: g["bills"]["OW-A"].update(total=100001))
        self.bad(lambda g, r: g.update(fail=True))
        self.bad(lambda g, r: r["joined-json"]["wire"][0].update(sha="x"))
        self.bad(lambda g, r: r["parallel"]["wire"][0].update(tls="clear"))
        self.bad(lambda g, r: r["after"]["page"].update(blank=False))
        self.bad(lambda g, r: r["history-json"]["checked"]["items"].pop())
        self.bad(lambda g, r: r["joined-html"]["page"]["draw"].clear())

    def test_public(self):
        run = json.loads(lab.PATH.read_bytes())["runs"][0]
        world = run["worlds"]["plain"]
        g = world["groups"]["04524"]
        for method in lab.METHODS:
            head, doc, quotes, _ = lab.packet(world["frames"], g, "04524", method)
            self.assertEqual(head[2], "04524")
            self.assertEqual(head[5] - head[4], 25000)
            self.assertEqual(len(json.loads(quotes)), 9)
            self.assertNotIn("budget", doc)
            self.assertNotIn("consent", doc)
            self.assertNotIn("63122", doc)
