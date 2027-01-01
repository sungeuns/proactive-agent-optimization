import copy
import json
import unittest

from optional import catch_renew_rebound as lab
from optional import catch_renew_rebound_kit as kit

iv = lab.iv
p = lab.policy


class Timeline(unittest.TestCase):
    def setUp(self):
        self.data = {
            "until": 1500,
            "states": [[0, "wait"], [100, "ok"]],
            "pixels": [[0, "blank"]]
            + [[t, "match"] for t in range(100, 1200, 100)]
            + [[1200, "blank"]],
        }

    def test_exact(self):
        r = iv.grade(self.data)
        self.assertTrue(r["hit"] and r["clean"])
        self.assertEqual(r["best_ms"], 1000)
        self.data["pixels"][-2][0] -= 1
        self.assertFalse(iv.grade(self.data)["hit"])

    def test_breaks(self):
        for change in ("unknown", "wrong", "blank"):
            row = copy.deepcopy(self.data)
            row["pixels"][4][1] = change
            self.assertFalse(iv.grade(row)["hit"])
        del self.data["pixels"][4]
        self.assertEqual(iv.grade(self.data)["gaps"], 1)
        self.assertFalse(iv.grade(self.data)["hit"])

    def test_between(self):
        self.data["states"].extend([[425, "stock"], [430, "ok"]])
        r = iv.grade(self.data)
        self.assertEqual(r["best_ms"], 600)
        self.assertFalse(r["hit"] or r["stock"])

    def test_unknown_and_closed(self):
        self.data["states"].append([1101, "stock"])
        self.data["pixels"].insert(-1, [1120, "match"])
        r = iv.grade(self.data)
        self.assertTrue(r["hit"] and r["stock"])
        self.assertFalse(r["clean"])
        self.assertEqual(r["stock_ms"], 0)
        self.data["pixels"].pop()
        self.assertFalse(iv.grade(self.data)["hit"])

    def test_keys(self):
        for raw in (
            b"[]",
            b'{"a":1,"a":2}',
            b'{"until":false}',
            b" " * 1048577,
            b"[[" * 4096,
        ):
            with self.assertRaises(ValueError):
                iv.load(raw)
        for key, value in (
            ("pixels", [[0, "blank"], [0, "match"]]),
            ("until", True),
            ("states", [[0, "ok"], [5, "revoked"], [6, "ok"]]),
            ("states", [[0, "yes"]]),
            ("pixels", [[0, "blank"], [1500, "blank"]]),
            ("private", 1),
        ):
            with self.assertRaises(ValueError):
                iv.grade({**self.data, key: value})

    def test_consent(self):
        for name in p.ARMS:
            for stage in p.STEPS:
                self.assertEqual(
                    p.next_action(name, stage, "ready", True, False), ("spent", False)
                )
                self.assertEqual(
                    p.next_action(name, stage, "spent", True, True), ("spent", False)
                )
        self.assertEqual(
            p.next_action("watch", "C", "idle", True, True), ("idle", True)
        )
        self.assertEqual(
            p.next_action("watch", "D", "ready", False, True), ("idle", False)
        )
        self.assertFalse(p.visible("A", "ready"))
        for x in (0, None, 1, "yes"):
            with self.assertRaises(ValueError):
                p.next_action("poll", "C", "ready", x, True)


class Rebound(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = lab.verified()
        cls.d = json.loads(lab.OUT.read_bytes())["main"]

    def test_audit(self):
        counts = lab.totals(self.rows)
        self.assertEqual(self.d["count"], 489)
        self.assertEqual(
            [r["hit"] for r in counts.values()], [8, 8, 12, 12, 10, 12, 18, 18]
        )
        self.assertEqual(
            [r["calls"] for r in counts.values()], [32, 32, 30, 30, 32, 30, 86, 24]
        )
        self.assertEqual(
            [r["first_bad"] for r in counts.values()], [4, 4, 0, 0, 6, 0, 0, 0]
        )
        self.assertEqual(
            [r["clean"] for r in counts.values()], [4, 4, 10, 10, 4, 8, 14, 14]
        )
        self.assertTrue(
            all(r["opportunity"] == 18 and r["gaps"] == 0 for r in counts.values())
        )
        self.assertEqual(sum(r["samples"] for r in counts.values()), 70752)

    def test_repetitions(self):
        for a, b in zip(self.rows[:16], self.rows[16:], strict=True):
            self.assertEqual(a["pattern"], b["pattern"])
            self.assertNotEqual(a["sku"], b["sku"])
            for k in lab.ARMS:
                for m in ("hit", "opportunity", "calls", "stock", "first", "shows"):
                    self.assertEqual(a["rows"][k][m], b["rows"][k][m])

    def test_pairs(self):
        for row in self.rows:
            for l, r in (("html", "offers"), ("text", "property"), ("poll", "watch")):
                for m in ("hit", "opportunity", "stock", "shows"):
                    self.assertEqual(row["rows"][l][m], row["rows"][r][m])

    def test_revoke(self):
        for j in (12, 13, 28, 29):
            c = self.d["cases"][j]
            for row in c["steps"][(2 if j % 16 == 12 else 3) :]:
                self.assertFalse(row["queries"] or any(x[1] for x in row["actions"]))

    def test_changed(self):
        for change in ("wrong", "hold", "missed", "frame", "price"):
            row = copy.deepcopy(self.d["cases"][11])
            if change == "wrong":
                row["steps"][3]["oracle"][3] = 200
            if change == "hold":
                row["steps"][3]["change"][2][2] = 0
            if change == "missed":
                row["steps"][4]["queries"].pop("watch")
            if change == "frame":
                row["samples"]["watch"][1][0] = self.d["references"][row["sku"]][2]
            if change == "price":
                row["active"][2][0][1] += 1
            with self.assertRaises(ValueError):
                lab.rowcheck(row, self.d)

    def test_kit(self):
        self.assertEqual(kit.UI.read_bytes(), kit.screen())
        self.assertEqual(kit.build(), kit.build())
        row = iv.load((lab.ROOT / kit.EX / "sample.json").read_bytes())
        self.assertEqual([row["best_ms"], row["stock_ms"]], [1314, 295])
