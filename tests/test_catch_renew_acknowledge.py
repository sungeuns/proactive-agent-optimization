"""Checks require only the frozen local evidence and standard library."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_acknowledge as study

BLANK, A, A_WAIT, B, WRONG = [f"{i:064x}" for i in range(5)]
LABELS = {BLANK: "blank", A: "A", A_WAIT: "A", B: "B", WRONG: "wrongA"}


def screen(*transitions):
    frames = []
    for tick in range(-50, 2251, 50):
        h = max([(-50, BLANK), *((t, key) for t, key in transitions if t <= tick)])[1]
        if not frames or frames[-1][0] != h:
            frames.append([h, []])
        frames[-1][1].append(tick)
    return {"frames": frames, "unstable": []}


class Decisions(unittest.TestCase):
    def test_exact_history_match(self):
        for app, body in [(True, False), (False, True), (False, False), (True, True)]:
            result = study.decision("history", 1010, hist=[(31, app, body)])
            self.assertEqual(result, "archived" if app and body else "notify")

    def test_history_and_counts_are_different(self):
        self.assertEqual(
            study.decision("counts", 1010, hist=[(31, True, True)]), "notify"
        )
        self.assertEqual(study.decision("history", 1010, counts=(1, 0, 1)), "busy")
        self.assertEqual(study.decision("safe", 1010, counts=(0, 1, 0)), "notify")

    def test_ambiguity_is_not_a_receipt(self):
        for value, normal, safe in (
            (None, "notify", "notify"),
            (0, "notify", "unknown"),
            (43, "receipt", "receipt"),
        ):
            self.assertEqual(study.decision("receipt", 1010, value), normal)
            self.assertEqual(study.decision("safe", 1010, value), safe)

    def test_remaining_budget(self):
        for policy, cut in (("retry", 1800), ("receipt", 1800), ("safe", 1300)):
            self.assertEqual(study.decision(policy, cut - 1), "notify")
            self.assertEqual(study.decision(policy, cut), "late")
            self.assertEqual(study.decision(policy, 1920), "late")

    def test_queue_change_alone_does_not_split_a_price(self):
        x = study.pixels(
            screen((100, A), (350, A_WAIT), (650, BLANK)), LABELS, "active"
        )
        self.assertTrue(x["screen"])
        self.assertFalse(x["repeat"])
        self.assertEqual(x["span_ms"], 500)

    def test_invalid_and_late_samples_disqualify_a_display(self):
        for values in (
            ((100, A), (650, WRONG), (700, BLANK)),
            ((100, A), (650, BLANK), (1950, A)),
            ((100, A), (500, B), (600, A), (950, BLANK)),
            ((100, A), (350, BLANK)),
        ):
            row = study.pixels(screen(*values), LABELS, "active")
            self.assertFalse(row["screen"])


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(study.lab.OUT.read_bytes())
        cls.data = study.verify()

    def row(self, scene, policy):
        b = self.doc["blocks"][study.SCENES.index(scene)]
        return deepcopy(next(r for r in b["rows"] if r["policy"] == policy))

    def test_design(self):
        self.assertEqual(self.data["overall"]["workers"], 1584)
        self.assertEqual(self.data["overall"]["broken"], 180)
        self.assertEqual(self.data["overall"]["drop"], 144)
        self.assertEqual(self.data["overall"]["kill"], 72)
        for g in self.data["by_scene"].values():
            self.assertEqual([m["trials"] for m in g.values()], [6] * 6)

    def test_reject_mutated_receipt(self):
        for kind in (
            "lookup",
            "loss",
            "return",
            "reply",
            "close",
            "stored",
            "id",
            "ttl",
        ):
            r = self.row("expired", "safe")
            source = r["actors"][1][3]
            recovery = r["actors"][3][3]
            if kind == "lookup":
                recovery[1][2] = 0
            elif kind == "loss":
                source[-1][0] = "return"
            elif kind == "return":
                recovery[-2][-1] += 1
            elif kind == "reply":
                r["actors"][2][3][-1][-1] += 1
            elif kind == "close":
                recovery[-1][1] = 1150
            elif kind == "stored":
                r["stored"] = []
            elif kind == "id":
                source[-2][-1] += 1
            else:
                next(e for e in source if e[0] == "notify")[3] += 1
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                study.receivers(r, "expired")

    def test_unanswered_socket_does_not_imply_missing_call(self):
        g = self.data["by_scene"]
        for p in ("receipt", "safe"):
            self.assertEqual(g["drop"][p]["notified"], 6)
            self.assertEqual(g["expired"][p]["receipt"], 6)
            self.assertEqual(g["expired"][p]["calls"], 6)
            self.assertEqual(g["active"][p]["calls"], 6)

    def test_crash_inside_receiver(self):
        for scene in ("before", "after"):
            for p in ("receipt", "safe"):
                lookup = self.row(scene, p)["actors"][3][3][1]
                self.assertEqual((lookup[0], lookup[2]), ("lookup", 0))
            results = self.data["by_scene"][scene]
            self.assertEqual(results["safe"]["unknown"], 6)
            self.assertEqual(results["receipt"]["rerun"], 6 if scene == "after" else 0)

    def test_deadline(self):
        a = self.data["by_scene"]
        self.assertEqual(a["tight"]["safe"]["none"], 6)
        self.assertEqual(a["tight"]["receipt"]["notified"], 6)
        self.assertEqual(sum(v["calls"] for v in a["past"].values()), 0)

    def test_same_ack_can_be_short_or_silent(self):
        numbers = self.data["by_reply"]
        self.assertEqual(
            [numbers[k]["trials"] for k in ("reused", "new", "none")], [60, 168, 168]
        )
        self.assertEqual(
            [numbers["reused"][k] for k in ("success", "short", "missing", "invalid")],
            [34, 12, 12, 2],
        )
        self.assertEqual(numbers["none"]["success"], 53)
        self.assertEqual(numbers["new"]["hidden"], 6)

    def test_closed_history_distinguishes_an_interrupted_receiver(self):
        for scene in ("before", "after"):
            self.assertEqual(self.data["by_scene"][scene]["history"]["success"], 6)
        r = self.row("after", "history")
        r["actors"][3][3][1][3][0][2] = False
        with self.assertRaises(ValueError):
            study.receivers(r, "after")

    def test_erasure_reexposes_without_independent_receipt(self):
        group = self.data["by_scene"]["purge"]
        self.assertEqual(group["history"]["rerun"], 6)
        self.assertEqual(group["history"]["repeat"], 5)
        self.assertEqual(group["history"]["invalid"], 1)
        self.assertEqual(group["receipt"]["success"], 6)
        for b in self.doc["blocks"]:
            if b["scene"] == "purge":
                for r in b["rows"]:
                    self.assertTrue(r["extra"][2])

    def test_cancel_pending_requires_ref(self):
        group = self.data["by_scene"]["paused"]
        for p in ("hold", "counts", "history"):
            self.assertEqual((group[p]["pending"], group[p]["late"]), (6, 6))
        for p in ("receipt", "safe", "retry"):
            self.assertEqual((group[p]["pending"], group[p]["late"]), (0, 0))
        self.assertEqual(sum(v["screen"] for v in group.values()), 0)

    def test_another_product_can_occupy_the_slot(self):
        group = self.data["by_scene"]["busy"]
        for p in ("history", "counts"):
            self.assertEqual(group[p]["busy"], 6)
            self.assertEqual(group[p]["missing"], 6)
        for p in ("receipt", "safe", "retry"):
            self.assertEqual(group[p]["success"], 6)
