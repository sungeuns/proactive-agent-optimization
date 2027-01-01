import copy
import json
import unittest

from optional import catch_renew_veto as lab


class Veto(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = lab.verified()
        cls.stats = lab.totals(cls.rows)
        cls.d = json.loads(lab.OUT.read_bytes())["main"]

    def test_bounds(self):
        self.assertEqual(self.stats["rescue"]["direct"], [0, 4.5])
        self.assertEqual(self.stats["verify"]["direct"], [44.5, 62.5])
        self.assertEqual(self.stats["tick"]["direct"], [1044, 1062])
        for row in self.rows:
            for result in row["details"].values():
                if result["delay"] is not None:
                    self.assertLessEqual(result["low"], result["delay"])
                    self.assertLessEqual(result["delay"] - result["low"], result["gap"])

    def test_metrics(self):
        self.assertEqual([v["calls"] for v in self.stats.values()], [0, 0, 18, 36, 36])
        self.assertEqual([v["miss"] for v in self.stats.values()], [6, 6, 0, 0, 0])
        self.assertEqual([v["wrong"] for v in self.stats.values()], [12, 0, 0, 0, 0])
        self.assertEqual(sum(v["points"] for v in self.stats.values()), 18275)
        self.assertEqual(sum(v["unknown"] for v in self.stats.values()), 1)

    def test_delays(self):
        for c in self.rows:
            if c["mode"] == "lost":
                self.assertTrue(c["details"]["only"]["miss"])
                self.assertGreater(c["details"]["rescue"]["delay"], 500)
            if c["mode"] in ("old", "other"):
                self.assertTrue(c["details"]["any"]["wrong"])
                self.assertFalse(c["details"]["rescue"]["wrong"])
            if c["mode"] == "direct":
                self.assertLess(
                    c["details"]["rescue"]["delay"], c["details"]["verify"]["low"]
                )

    def test_tamper(self):
        for name in ("seq", "id", "size", "time", "image"):
            c = copy.deepcopy(self.d["cases"][0])
            if name == "seq":
                c["signal"][0][1] = 1
            elif name == "id":
                c["signal"][0][0] = "WX-102"
            elif name == "size":
                c["signal"][2] += 1
            elif name == "time":
                c["seen"] = c["start"]
            else:
                c["samples"]["tick"][1][0] = self.d["references"][c["quote"][0]][2]
            with self.assertRaises(ValueError):
                lab.check(c, self.d, 1)
