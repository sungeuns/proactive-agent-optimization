"""Offline checks of absolute quote expiry, socket evidence and calibrated frames."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_lease as study

lab = study.lab
BLANK, OLD, NEW, WRONG = [f"{i:064x}" for i in range(4)]
LABELS = {BLANK: "blank", OLD: "old", NEW: "new", WRONG: "wrongNew"}


def pixels(scene, *transitions):
    frames = []
    for t in range(-50, 3101, 50):
        h = max([(-50, BLANK), *((a, key) for a, key in transitions if a <= t)])[1]
        if not frames or frames[-1][0] != h:
            frames.append([h, []])
        frames[-1][1].append(t)
    return study.pixels({"frames": frames, "unstable": []}, LABELS, scene)


class Rules(unittest.TestCase):
    def test_quote_totals_and_change(self):
        for scene in study.SCENES:
            for at in (899, 900, 2500):
                terms = lab.values(scene, at)
                self.assertEqual(terms, study.expected(scene, at))
                lab.check_terms(terms)
        for pos, v in [(0, True), (1, 99999), (2, 0), (3, 1), (4, 0), (5, False)]:
            bad = lab.values("dead", 900)
            bad[pos] = v
            with self.assertRaises(RuntimeError):
                lab.check_terms(bad)

    def test_one_stale_sample_does_not_disappear_from_counts(self):
        x = pixels("dead", (100, OLD), (950, NEW), (2800, BLANK))
        self.assertEqual(x["stale_ms"], 0)
        self.assertTrue(x["stale"])
        self.assertTrue(x["success"])
        self.assertFalse(x["zero"])

    def test_different_intervals_do_not_add_to_valid_span(self):
        x = pixels(
            "late",
            (100, OLD),
            (900, BLANK),
            (1100, NEW),
            (1550, BLANK),
            (2400, NEW),
            (2800, BLANK),
        )
        self.assertFalse(x["held"])
        self.assertEqual(x["valid_ms"], 400)

    def test_reappearing_old_price_after_pause(self):
        x = pixels(
            "parked", (100, OLD), (750, BLANK), (1450, OLD), (1750, NEW), (2800, BLANK)
        )
        self.assertEqual(x["stale_ms"], 250)
        self.assertTrue(x["queued_again"])
        self.assertTrue(x["held"])
        self.assertFalse(x["success"])

    def test_price_still_valid_gap(self):
        x = pixels("same", (100, OLD), (850, BLANK), (1750, OLD), (2800, BLANK))
        self.assertTrue(x["success"])
        self.assertTrue(x["old_again"])
        self.assertEqual(x["between_ms"], 850)

    def test_stockout_and_last_sample(self):
        self.assertTrue(pixels("sold", (100, OLD), (1000, BLANK))["sold_clear"])
        self.assertFalse(pixels("sold", (100, OLD), (1050, BLANK))["sold_clear"])
        x = pixels("online", (100, OLD), (900, NEW), (2700, BLANK))
        self.assertFalse(x["success"])
        self.assertGreater(x["valid_ms"], 500)

    def test_price_off_by_one_and_after_expiry(self):
        x = pixels("online", (100, OLD), (900, NEW), (2800, WRONG), (2850, BLANK))
        self.assertTrue(x["invalid"])
        self.assertFalse(x["success"])
        y = pixels("online", (100, OLD), (900, NEW), (2950, BLANK))
        self.assertTrue(y["late"])
        self.assertFalse(y["success"])


class Measured(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.OUT.read_bytes())
        cls.data = study.verify()

    def row(self, scene, policy):
        block = self.doc["blocks"][study.SCENES.index(scene)]
        return deepcopy(next(r for r in block["rows"] if r["policy"] == policy))

    def test_schedule(self):
        self.assertEqual(self.data["overall"]["workers"], 492)
        self.assertEqual(self.data["overall"]["killed"], 72)
        for group in self.data["by_scene"].values():
            self.assertEqual([m["trials"] for m in group.values()], [6] * 6)

    def test_tamper(self):
        for kind in (
            "total",
            "old",
            "ttl",
            "slot",
            "journal",
            "kill",
            "role",
            "query",
            "reconnect",
        ):
            r = self.row("dead", "brief")
            sender = r["actors"][0]
            display = next(e for e in sender[3] if e[0] == "show")
            if kind == "total":
                r["wire"][0][-1][-1] += 1
            elif kind == "old":
                display[3] = "new"
            elif kind == "ttl":
                display[-1] += 10
            elif kind == "slot":
                display[4] = 45
            elif kind == "journal":
                r["journal"][0][-1] += 100
            elif kind == "kill":
                sender[2] = 0
            elif kind == "role":
                sender[0] = 1
            elif kind == "query":
                r["wire"][0][1] = "poll"
            elif kind == "reconnect":
                r["events"][-1][1] = 500
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                study.transport(r, "dead")

    def test_lost_notice_boundary_sensitivity(self):
        arms = self.data["by_scene"]["lost"]
        self.assertEqual(
            (arms["push"]["wrong_duration"], arms["poll"]["wrong_duration"]),
            (11209, 678),
        )
        self.assertEqual(
            (arms["push"]["widened_duration"], arms["poll"]["widened_duration"]),
            (11322, 790),
        )
        self.assertEqual((arms["push"]["new_held"], arms["poll"]["new_held"]), (0, 6))
        self.assertEqual((arms["push"]["gets"], arms["poll"]["gets"]), (6, 54))

    def test_partial_display_is_not_a_recovered_sale(self):
        for arm in self.data["by_scene"]["late"].values():
            self.assertEqual(arm["new_seen"], 6)
            self.assertEqual(arm["held"], 0)

    def test_guard_retires_pending_id_before_resume(self):
        arms = self.data["by_scene"]["parked"]
        self.assertEqual(arms["guard"]["confirmed_cancel"], 6)
        self.assertEqual(arms["guard"]["queued_again"], 0)
        self.assertEqual(arms["brief"]["queued_again"], 6)
        self.assertEqual(arms["brief"]["pending"], 6)
        self.assertEqual(arms["brief"]["gets"], arms["guard"]["gets"])
        r = self.row("parked", "guard")
        r["queue"][3][3] = 1
        with self.assertRaises(ValueError):
            study.audit_row(r, self.doc["templates"][0], "parked")

    def test_cost_of_withdrawing_a_valid_price(self):
        arms = self.data["by_scene"]["same"]
        self.assertEqual(
            (arms["withdraw"]["old_again"], arms["poll"]["old_again"]), (6, 0)
        )
        self.assertEqual(arms["withdraw"]["between_ms"], [887, 894])

    def test_fail_closed_during_stockout(self):
        for arm in self.data["by_scene"]["sold"].values():
            self.assertEqual(arm["after_grace"], 6)
            self.assertEqual(arm["success"], 0)

    def test_changed_tolerance_does_not_redefine_primary(self):
        g = self.data["by_policy"]
        self.assertEqual([x["grace_250"] for x in g.values()], [18, 24, 42, 18, 48, 54])
        for arm in g.values():
            self.assertEqual(arm["grace_100"], arm["success"])
            self.assertLessEqual(arm["grace_0"], arm["success"])
            self.assertLessEqual(arm["success"], arm["grace_250"])
            self.assertLessEqual(arm["grace_250"], arm["grace_500"])
