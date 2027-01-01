"""Counterfactual checks against raw store readings, device pixels and hook activity."""

import copy
import io
import unittest
import zipfile
from unittest.mock import patch

from optional import lantern_check as c
from optional import lantern_clock_check as w
from tools import roster_kit as kit
from tools.sale_times import Invalid


class Trial(unittest.TestCase):
    def test_frozen(self):
        for module in (c, w):
            with patch.object(module, "PIN", "bad"), self.assertRaises(Invalid):
                module.load()
        with patch.object(w, "PILOT_PIN", "bad"), self.assertRaises(Invalid):
            w.load(True)

    def test_actions(self):
        data = c.load()
        for log in data["shops"]:
            rows = {x["event"]: x for x in log["trials"]}
            self.assertEqual(rows["release"]["hooks"], ["meta"])
            self.assertEqual(rows["lapse"]["hooks"], [])
            self.assertEqual(rows["hold"]["hooks"], [])
            self.assertEqual(rows["same"]["hooks"], ["update"])
            self.assertEqual(rows["increment"]["hooks"], ["up"])
            self.assertEqual(rows["cancel"]["reads"], [])
            self.assertEqual(rows["cancel"]["shown"], [])
            self.assertIn("warm", rows["increment"]["shown"])
            self.assertNotIn("warm", rows["converted"]["shown"])
            for x in rows.values():
                if x["last"]:
                    self.assertEqual(x["last"]["reset"], x["last"]["cold"])
                self.assertEqual(
                    "cold" in x["shown"], c.eligible(x) or x["event"] == "late"
                )
        scores = c.check(data)
        for field, expected in [
            ("hit", [8, 8, 8, 6, 8, 8]),
            ("wrong", [20, 14, 8, 14, 2, 2]),
            ("reads", [0, 8, 16, 28, 28, 28]),
        ]:
            self.assertEqual([scores[k][field] for k in c.ORDER], expected)

    def test_screen_rejections(self):
        data = c.load()
        for index, key, value in (
            (0, "ms", 499),
            (1, "hooks", []),
            (2, "reads", []),
            (3, "count", {}),
            (4, "reference", None),
            (5, "shown", []),
            (6, "last", {}),
            (7, "shop", True),
            (9, "visible", {}),
            (13, "reads", ["reset"]),
            (14, "verdict", {}),
        ):
            obj = copy.deepcopy(data)
            obj["shops"][0]["trials"][index][key] = value
            with self.subTest(index=index), self.assertRaises(Invalid):
                c.check(obj)

    def test_check_view(self):
        rows = c.viewer()["trials"]
        self.assertEqual(len(rows), 30)
        self.assertEqual(sum(x["eligible"] for x in rows), 8)
        self.assertEqual(sum(len(x["shown"]) for x in rows), 106)
        self.assertTrue(
            all(
                set(x) == {"event", "shop", "eligible", "reads", "hooks", "shown"}
                for x in rows
            )
        )

    def test_lag(self):
        for pilot in (True, False):
            data = w.load(pilot)
            groups = w.check(data, pilot)
            self.assertEqual(
                groups["main"]["base"], {"hits": 32, "wrong": 32, "missed": 0}
            )
            for item in data["trials"]:
                if item["event"] == "cancel":
                    self.assertIsNone(item["elapsedUs"])
                    self.assertEqual(item["state"], "hold")
                if item["event"] in ("delay", "afterDelay"):
                    self.assertEqual(item["state"], "hold")
                    self.assertGreaterEqual(item["elapsedUs"], 300000)
                if not pilot and item["event"] in ("same", "converted"):
                    self.assertTrue(w.allowed(item))
                    self.assertEqual(item["signal"], "hold")
            for events in (w.EVENTS,) if pilot else (w.EVENTS, w.EXTRA):
                group = [x for x in data["trials"] if x["event"] in events]
                self.assertEqual(w.evaluate(group), w.evaluate(group, "base", 250))
                if not pilot:
                    self.assertEqual(
                        w.evaluate(group, "quiet"), w.evaluate(group, "signal", 250)
                    )
                for key in ("hits", "wrong"):
                    outcomes = [
                        w.evaluate(group, "base", window)[key] for window in w.WINDOWS
                    ]
                    self.assertEqual(outcomes, sorted(outcomes))

    def test_clock_rejections(self):
        data = w.load()
        for index, k, value in [
            (0, "count", {}),
            (0, "round", False),
            (1, "readUs", 0),
            (2, "last", True),
            (3, "size", 100),
            (4, "hooks", []),
            (6, "elapsedUs", 200000),
            (8, "base", "hold"),
            (10, "state", "matched"),
            (96, "quiet", "matched"),
            (98, "signal", "matched"),
            (100, "cart", [10000, 0, 94200]),
        ]:
            mutant = copy.deepcopy(data)
            mutant["trials"][index][k] = value
            with self.subTest(index=index, key=k), self.assertRaises(Invalid):
                w.check(mutant)

    def test_offline_kit(self):
        with zipfile.ZipFile(io.BytesIO(kit.package())) as z:
            for name in (
                "tools/lantern_check.cjs",
                "tests/lantern-check.test.cjs",
                "examples/lantern/check.cjs",
                "examples/lantern/check.php",
                "pilot/lantern-check.ko.md",
            ):
                self.assertEqual(
                    z.read(kit.NAME + "/" + name), (c.d.ROOT / name).read_bytes()
                )


class Changes(unittest.TestCase):
    def test_action_intervention(self):
        from optional import lantern_cue as m

        before = m.check(m.load())
        after = m.check(m.load(True), True)
        self.assertEqual(before, {k: after[k] for k in m.MODES})
        self.assertEqual(after["always"], {"hits": 4, "wrong": 1, "reads": 17})
        self.assertEqual(after["focus"], {"hits": 5, "wrong": 1, "reads": 17})
        self.assertEqual(after["pending"], {"hits": 5, "wrong": 3, "reads": 13})

    def test_after_observation(self):
        from optional import lantern_cue as m

        rows = {x["event"]: x for x in m.load(True)["trials"]}
        self.assertEqual(rows["late"]["shown"], [*m.MODES, "focus"])
        self.assertFalse(rows["cancel"]["reads"])
        self.assertIn("focus", rows["other"]["shown"])
        for name in ("loss", "shipping", "price", "hold", "lapse"):
            self.assertNotIn("focus", rows[name]["shown"])

    def test_reject_damaged_evidence(self):
        from optional import lantern_cue as m

        data = m.load(True)
        for i, k, v in (
            (0, "visible", {}),
            (2, "decisions", []),
            (3, "held", 1),
            (7, "source", []),
            (12, "public", None),
            (13, "reads", ["always"]),
            (16, "reference", [10000, 0, 94200]),
            (17, "signals", ["up"]),
        ):
            obj = copy.deepcopy(data)
            obj["trials"][i][k] = v
            with self.subTest(index=i), self.assertRaises(Invalid):
                m.check(obj, True)
